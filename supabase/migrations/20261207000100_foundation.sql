-- POLITIC AI - 0100 fundação
-- Perfis com UF permanente, administradores e funções auxiliares de autorização.
-- Requer o ambiente Supabase (schema auth, papéis anon/authenticated/service_role).

create schema if not exists private;
revoke all on schema private from public;
grant usage on schema private to authenticated, service_role;

create schema if not exists extensions;
create extension if not exists pg_trgm with schema extensions;

-- ---------------------------------------------------------------------------
-- Unidades da Federação (27). Códigos IBGE oficiais.
-- ---------------------------------------------------------------------------
create table public.ufs (
  sigla        char(2) primary key check (sigla ~ '^[A-Z]{2}$'),
  codigo_ibge  smallint not null unique,
  nome         text not null,
  regiao       text not null
);

insert into public.ufs (sigla, codigo_ibge, nome, regiao) values
  ('RO', 11, 'Rondônia', 'Norte'),
  ('AC', 12, 'Acre', 'Norte'),
  ('AM', 13, 'Amazonas', 'Norte'),
  ('RR', 14, 'Roraima', 'Norte'),
  ('PA', 15, 'Pará', 'Norte'),
  ('AP', 16, 'Amapá', 'Norte'),
  ('TO', 17, 'Tocantins', 'Norte'),
  ('MA', 21, 'Maranhão', 'Nordeste'),
  ('PI', 22, 'Piauí', 'Nordeste'),
  ('CE', 23, 'Ceará', 'Nordeste'),
  ('RN', 24, 'Rio Grande do Norte', 'Nordeste'),
  ('PB', 25, 'Paraíba', 'Nordeste'),
  ('PE', 26, 'Pernambuco', 'Nordeste'),
  ('AL', 27, 'Alagoas', 'Nordeste'),
  ('SE', 28, 'Sergipe', 'Nordeste'),
  ('BA', 29, 'Bahia', 'Nordeste'),
  ('MG', 31, 'Minas Gerais', 'Sudeste'),
  ('ES', 32, 'Espírito Santo', 'Sudeste'),
  ('RJ', 33, 'Rio de Janeiro', 'Sudeste'),
  ('SP', 35, 'São Paulo', 'Sudeste'),
  ('PR', 41, 'Paraná', 'Sul'),
  ('SC', 42, 'Santa Catarina', 'Sul'),
  ('RS', 43, 'Rio Grande do Sul', 'Sul'),
  ('MS', 50, 'Mato Grosso do Sul', 'Centro-Oeste'),
  ('MT', 51, 'Mato Grosso', 'Centro-Oeste'),
  ('GO', 52, 'Goiás', 'Centro-Oeste'),
  ('DF', 53, 'Distrito Federal', 'Centro-Oeste');

alter table public.ufs enable row level security;
create policy ufs_leitura on public.ufs for select to anon, authenticated using (true);
grant select on public.ufs to anon, authenticated;

-- ---------------------------------------------------------------------------
-- Perfis: um por usuário do Supabase Auth. A UF é gravada uma única vez.
-- ---------------------------------------------------------------------------
create table public.profiles (
  user_id          uuid primary key references auth.users (id) on delete cascade,
  uf               char(2) references public.ufs (sigla),
  uf_confirmed_at  timestamptz,
  blocked          boolean not null default false,
  blocked_reason   text,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  constraint profiles_uf_confirmacao check ((uf is null) = (uf_confirmed_at is null))
);

create table public.admins (
  user_id     uuid primary key references auth.users (id) on delete cascade,
  granted_at  timestamptz not null default now(),
  note        text
);

-- Cria o perfil automaticamente quando o Supabase Auth cria o usuário.
create function private.handle_new_user() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.profiles (user_id) values (new.id) on conflict do nothing;
  return new;
end;
$$;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function private.handle_new_user();

-- Perfis para usuários que já existiam antes desta migração.
insert into public.profiles (user_id) select id from auth.users on conflict do nothing;

-- ---------------------------------------------------------------------------
-- Funções de autorização usadas pelas políticas RLS.
-- SECURITY DEFINER com search_path vazio: leem o perfil do usuário autenticado
-- (auth.uid() vem do JWT verificado), nunca de um valor enviado pelo cliente.
-- ---------------------------------------------------------------------------
create function private.current_uf() returns char(2)
language sql stable security definer set search_path = '' as $$
  select p.uf from public.profiles p
  where p.user_id = auth.uid() and not p.blocked
$$;

create function private.is_admin() returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select 1 from public.admins a
    join public.profiles p on p.user_id = a.user_id
    where a.user_id = auth.uid() and not p.blocked
  )
$$;

-- Pode ver dados da UF informada? (admin vê todas; usuário comum só a sua.)
create function private.can_read_uf(p_uf text) returns boolean
language sql stable security definer set search_path = '' as $$
  select private.is_admin()
      or (p_uf is not null and p_uf = private.current_uf())
$$;

revoke all on function private.current_uf(), private.is_admin(), private.can_read_uf(text) from public;
grant execute on function private.current_uf(), private.is_admin(), private.can_read_uf(text)
  to authenticated, service_role;
revoke all on function private.handle_new_user() from public;
