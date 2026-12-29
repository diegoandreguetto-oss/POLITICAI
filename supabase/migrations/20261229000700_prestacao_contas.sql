-- Prestação de contas eleitorais de candidatos: receitas e despesas contratadas, linha a linha.
-- CPF de pessoas físicas não é armazenado (só CNPJ de empresas e órgãos).
create table public.receitas_candidatos (
  ano                  smallint not null,
  sg_uf                char(2) not null,
  id_lancamento        text not null,     -- 'S' + SQ_RECEITA (2018+) ou 'L' + linha do arquivo (2012-2016)
  sg_ue                text,
  nm_ue                text,
  sq_candidato         bigint not null,
  nr_candidato         integer,
  ds_cargo             text,
  sg_partido           text,
  tp_prestacao_contas  text,
  ds_fonte_receita     text,
  ds_origem_receita    text,
  ds_natureza_receita  text,
  ds_especie_receita   text,
  nm_doador            text,
  nr_cnpj_doador       text,
  ds_cnae_doador       text,
  sg_partido_doador    text,
  dt_receita           date,
  ds_receita           text,
  vr_receita           numeric(16, 2) not null,
  carga_id             bigint,
  primary key (ano, sg_uf, id_lancamento)
) partition by list (ano);

create table public.despesas_candidatos (
  ano                  smallint not null,
  sg_uf                char(2) not null,
  id_lancamento        text not null,
  sg_ue                text,
  nm_ue                text,
  sq_candidato         bigint not null,
  nr_candidato         integer,
  ds_cargo             text,
  sg_partido           text,
  tp_prestacao_contas  text,
  ds_tipo_fornecedor   text,
  nm_fornecedor        text,
  nr_cnpj_fornecedor   text,
  ds_cnae_fornecedor   text,
  ds_origem_despesa    text,
  dt_despesa           date,
  ds_despesa           text,
  vr_despesa           numeric(16, 2) not null,
  carga_id             bigint,
  primary key (ano, sg_uf, id_lancamento)
) partition by list (ano);

do $$
declare
  v_ano int;
  v_tab text;
begin
  for v_ano in 2012..2030 loop
    foreach v_tab in array array['receitas_candidatos', 'despesas_candidatos'] loop
      execute format('create table public.%I partition of public.%I for values in (%s)',
                     v_tab || '_' || v_ano, v_tab, v_ano);
    end loop;
  end loop;
end;
$$;
create index receitas_candidato on public.receitas_candidatos (ano, sq_candidato);
create index despesas_candidato on public.despesas_candidatos (ano, sq_candidato);

revoke all on public.receitas_candidatos, public.despesas_candidatos from anon, authenticated;
grant select on public.receitas_candidatos, public.despesas_candidatos to authenticated;

do $$
declare
  r record;
begin
  for r in select c.relname from pg_inherits i
             join pg_class c on c.oid = i.inhrelid
             join pg_class p on p.oid = i.inhparent
             join pg_namespace n on n.oid = c.relnamespace
            where n.nspname = 'public' and c.relkind = 'r'
              and p.relname in ('receitas_candidatos', 'despesas_candidatos') loop
    execute format('revoke all on public.%I from anon, authenticated', r.relname);
    execute format('alter table public.%I enable row level security', r.relname);
  end loop;
end;
$$;

alter table public.receitas_candidatos enable row level security;
alter table public.despesas_candidatos enable row level security;

create policy receitas_uf on public.receitas_candidatos for select to authenticated
  using ((select private.is_admin())
         or ((select private.current_uf()) is not null
             and (sg_uf = (select private.current_uf()) or sg_uf = 'BR')));
create policy despesas_uf on public.despesas_candidatos for select to authenticated
  using ((select private.is_admin())
         or ((select private.current_uf()) is not null
             and (sg_uf = (select private.current_uf()) or sg_uf = 'BR')));
