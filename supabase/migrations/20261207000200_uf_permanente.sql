-- POLITIC AI - 0200 UF permanente, administração e auditoria imutável.

-- ---------------------------------------------------------------------------
-- Auditoria de troca de UF (somente inserção; nunca alterada ou apagada).
-- ---------------------------------------------------------------------------
create table public.uf_change_audit (
  id             bigint generated always as identity primary key,
  admin_id       uuid not null references auth.users (id),
  user_id        uuid not null references auth.users (id),
  uf_before      char(2),
  uf_after       char(2) not null references public.ufs (sigla),
  justificativa  text not null check (length(btrim(justificativa)) >= 15),
  txid           bigint not null default txid_current(),
  created_at     timestamptz not null default now()
);

-- Auditoria de outras ações administrativas (bloqueio, desbloqueio).
create table public.admin_action_audit (
  id             bigint generated always as identity primary key,
  admin_id       uuid not null references auth.users (id),
  user_id        uuid references auth.users (id),
  acao           text not null,
  detalhes       jsonb not null default '{}'::jsonb,
  justificativa  text not null check (length(btrim(justificativa)) >= 15),
  created_at     timestamptz not null default now()
);

create function private.audit_is_immutable() returns trigger
language plpgsql set search_path = '' as $$
begin
  raise exception 'Registros de auditoria são imutáveis (%).', tg_table_name
    using errcode = '42501';
end;
$$;

create trigger uf_change_audit_imutavel
  before update or delete on public.uf_change_audit
  for each row execute function private.audit_is_immutable();
create trigger uf_change_audit_sem_truncate
  before truncate on public.uf_change_audit
  for each statement execute function private.audit_is_immutable();
create trigger admin_action_audit_imutavel
  before update or delete on public.admin_action_audit
  for each row execute function private.audit_is_immutable();
create trigger admin_action_audit_sem_truncate
  before truncate on public.admin_action_audit
  for each statement execute function private.audit_is_immutable();

-- ---------------------------------------------------------------------------
-- Trava da UF no banco. Vale para QUALQUER papel (inclusive service_role):
-- uma UF já gravada só muda se, na mesma transação, existir o registro de
-- auditoria correspondente criado pela função administrativa.
-- ---------------------------------------------------------------------------
create function private.guard_profile_update() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if new.user_id is distinct from old.user_id then
    raise exception 'user_id não pode ser alterado' using errcode = '42501';
  end if;

  if old.uf is not null and (new.uf is distinct from old.uf
                             or new.uf_confirmed_at is distinct from old.uf_confirmed_at) then
    if not exists (
      select 1 from public.uf_change_audit a
      where a.txid = txid_current()
        and a.user_id = new.user_id
        and a.uf_before is not distinct from old.uf
        and a.uf_after = new.uf
    ) then
      raise exception 'A UF do usuário é permanente e não pode ser alterada.'
        using errcode = '42501';
    end if;
  end if;

  new.updated_at := now();
  return new;
end;
$$;

create trigger profiles_guard
  before update on public.profiles
  for each row execute function private.guard_profile_update();

-- ---------------------------------------------------------------------------
-- Privilégios mínimos: usuários comuns não alteram tabelas diretamente.
-- ---------------------------------------------------------------------------
revoke all on public.profiles, public.admins, public.uf_change_audit, public.admin_action_audit
  from anon, authenticated;
grant select on public.profiles, public.admins to authenticated;
grant select on public.uf_change_audit, public.admin_action_audit to authenticated;

alter table public.profiles enable row level security;
alter table public.admins enable row level security;
alter table public.uf_change_audit enable row level security;
alter table public.admin_action_audit enable row level security;

create policy profiles_proprio_ou_admin on public.profiles for select to authenticated
  using (user_id = (select auth.uid()) or (select private.is_admin()));
create policy admins_proprio on public.admins for select to authenticated
  using (user_id = (select auth.uid()) or (select private.is_admin()));
create policy uf_audit_admin on public.uf_change_audit for select to authenticated
  using ((select private.is_admin()));
create policy admin_audit_admin on public.admin_action_audit for select to authenticated
  using ((select private.is_admin()));

-- ---------------------------------------------------------------------------
-- RPC: o próprio usuário escolhe sua UF uma única vez.
-- ---------------------------------------------------------------------------
create function public.select_my_uf(p_uf text) returns public.profiles
language plpgsql security definer set search_path = '' as $$
declare
  v_uid uuid := auth.uid();
  v_uf  char(2) := upper(btrim(p_uf));
  v_row public.profiles;
begin
  if v_uid is null then
    raise exception 'Não autenticado.' using errcode = '42501';
  end if;
  if not exists (select 1 from public.ufs where sigla = v_uf) then
    raise exception 'UF inválida: %', p_uf using errcode = '22023';
  end if;

  insert into public.profiles (user_id) values (v_uid) on conflict do nothing;

  update public.profiles
     set uf = v_uf, uf_confirmed_at = now()
   where user_id = v_uid and uf is null and not blocked
  returning * into v_row;

  if v_row.user_id is null then
    if exists (select 1 from public.profiles where user_id = v_uid and blocked) then
      raise exception 'Usuário bloqueado.' using errcode = '42501';
    end if;
    raise exception 'A UF já foi definida e é permanente.' using errcode = '42501';
  end if;
  return v_row;
end;
$$;

-- ---------------------------------------------------------------------------
-- RPC administrativa: troca excepcional de UF, com justificativa e auditoria.
-- ---------------------------------------------------------------------------
create function public.admin_change_uf(p_user_id uuid, p_new_uf text, p_justificativa text)
returns public.uf_change_audit
language plpgsql security definer set search_path = '' as $$
declare
  v_admin uuid := auth.uid();
  v_uf    char(2) := upper(btrim(p_new_uf));
  v_old   char(2);
  v_audit public.uf_change_audit;
begin
  if v_admin is null or not private.is_admin() then
    raise exception 'Apenas administradores.' using errcode = '42501';
  end if;
  if p_user_id = v_admin then
    raise exception 'Administrador não pode alterar a própria UF.' using errcode = '42501';
  end if;
  if p_justificativa is null or length(btrim(p_justificativa)) < 15 then
    raise exception 'Justificativa obrigatória (mínimo 15 caracteres).' using errcode = '22023';
  end if;
  if not exists (select 1 from public.ufs where sigla = v_uf) then
    raise exception 'UF inválida: %', p_new_uf using errcode = '22023';
  end if;

  select uf into v_old from public.profiles where user_id = p_user_id for update;
  if not found then
    raise exception 'Usuário não encontrado.' using errcode = 'P0002';
  end if;
  if v_old = v_uf then
    raise exception 'O usuário já está na UF %.', v_uf using errcode = '22023';
  end if;

  insert into public.uf_change_audit (admin_id, user_id, uf_before, uf_after, justificativa)
  values (v_admin, p_user_id, v_old, v_uf, btrim(p_justificativa))
  returning * into v_audit;

  update public.profiles
     set uf = v_uf, uf_confirmed_at = now()
   where user_id = p_user_id;

  return v_audit;
end;
$$;

-- ---------------------------------------------------------------------------
-- RPC administrativa: bloquear / desbloquear usuário.
-- ---------------------------------------------------------------------------
create function public.admin_set_blocked(p_user_id uuid, p_blocked boolean, p_justificativa text)
returns public.profiles
language plpgsql security definer set search_path = '' as $$
declare
  v_admin uuid := auth.uid();
  v_row   public.profiles;
begin
  if v_admin is null or not private.is_admin() then
    raise exception 'Apenas administradores.' using errcode = '42501';
  end if;
  if p_user_id = v_admin then
    raise exception 'Administrador não pode bloquear a si mesmo.' using errcode = '42501';
  end if;
  if p_justificativa is null or length(btrim(p_justificativa)) < 15 then
    raise exception 'Justificativa obrigatória (mínimo 15 caracteres).' using errcode = '22023';
  end if;

  update public.profiles
     set blocked = p_blocked,
         blocked_reason = case when p_blocked then btrim(p_justificativa) else null end
   where user_id = p_user_id
  returning * into v_row;
  if v_row.user_id is null then
    raise exception 'Usuário não encontrado.' using errcode = 'P0002';
  end if;

  insert into public.admin_action_audit (admin_id, user_id, acao, detalhes, justificativa)
  values (v_admin, p_user_id, case when p_blocked then 'bloquear' else 'desbloquear' end,
          '{}'::jsonb, btrim(p_justificativa));
  return v_row;
end;
$$;

-- ---------------------------------------------------------------------------
-- RPC administrativa: listar usuários (e-mail vem de auth.users).
-- ---------------------------------------------------------------------------
create function public.admin_list_users(p_busca text default null, p_limit int default 50, p_offset int default 0)
returns table (user_id uuid, email text, uf char(2), uf_confirmed_at timestamptz,
               blocked boolean, is_admin boolean, created_at timestamptz)
language plpgsql stable security definer set search_path = '' as $$
begin
  if not private.is_admin() then
    raise exception 'Apenas administradores.' using errcode = '42501';
  end if;
  return query
    select p.user_id, u.email::text, p.uf, p.uf_confirmed_at, p.blocked,
           exists (select 1 from public.admins a where a.user_id = p.user_id), p.created_at
      from public.profiles p
      join auth.users u on u.id = p.user_id
     where p_busca is null or u.email ilike '%' || p_busca || '%'
     order by p.created_at desc
     limit least(greatest(p_limit, 1), 200) offset greatest(p_offset, 0);
end;
$$;

revoke all on function public.select_my_uf(text) from public, anon;
revoke all on function public.admin_change_uf(uuid, text, text) from public, anon;
revoke all on function public.admin_set_blocked(uuid, boolean, text) from public, anon;
revoke all on function public.admin_list_users(text, int, int) from public, anon;
grant execute on function public.select_my_uf(text) to authenticated;
grant execute on function public.admin_change_uf(uuid, text, text) to authenticated;
grant execute on function public.admin_set_blocked(uuid, boolean, text) to authenticated;
grant execute on function public.admin_list_users(text, int, int) to authenticated;

revoke all on function private.guard_profile_update(), private.audit_is_immutable() from public;
