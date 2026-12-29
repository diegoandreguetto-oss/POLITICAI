-- POLITIC AI - modo "banco no próprio servidor" (ex.: Oracle Cloud).
-- O login continua no Supabase Auth; os dados ficam neste PostgreSQL.
-- Este arquivo cria o mínimo do schema `auth` que as migrações usam:
--   * auth.users: espelho (id, e-mail) dos usuários do Supabase Auth. A API grava aqui
--     somente depois de validar o token do usuário no Supabase.
--   * auth.uid(): lê o id do usuário das claims gravadas pela API na transação.
-- Os papéis anon/authenticated/service_role são criados pelo instalador (exige superusuário).
-- NÃO aplicar no Supabase hospedado (lá o schema auth já existe).

do $$
begin
  if (select count(*) from pg_roles where rolname in ('anon', 'authenticated', 'service_role')) <> 3 then
    raise exception 'Crie antes os papéis anon, authenticated e service_role (ver deploy/oracle/instalar.sh).';
  end if;
end;
$$;

create schema if not exists auth;
revoke all on schema auth from public;
grant usage on schema auth to anon, authenticated, service_role;

create table if not exists auth.users (
  id          uuid primary key,
  email       text,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);
revoke all on auth.users from public, anon, authenticated;

create or replace function auth.uid() returns uuid language sql stable as $$
  select nullif(
    coalesce(current_setting('request.jwt.claim.sub', true),
             (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub')),
    '')::uuid
$$;

create or replace function auth.role() returns text language sql stable as $$
  select coalesce(current_setting('request.jwt.claim.role', true),
                  (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'role'))
$$;

revoke all on function auth.uid(), auth.role() from public;
grant execute on function auth.uid(), auth.role() to anon, authenticated, service_role;

grant usage on schema public to anon, authenticated, service_role;
