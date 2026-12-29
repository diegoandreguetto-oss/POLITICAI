-- Conjuntos adicionais do TSE: candidaturas (cadastro), bens declarados, perfil do eleitorado,
-- comparecimento/abstenção por perfil e pesquisas eleitorais registradas.
-- CPF, título de eleitor e e-mail dos candidatos NÃO são armazenados.

-- Totais de reconciliação passam a aceitar valores em reais (bens) e contagens.
alter table public.ingestao_cargas alter column total_votos_arquivo type numeric,
                                   alter column total_votos_banco type numeric;

create table public.candidaturas (
  ano                       smallint not null,
  sq_candidato              bigint not null,
  cd_eleicao                integer,
  sg_uf                     char(2) not null,          -- 'BR' para presidente
  sg_ue                     text,
  nm_ue                     text,
  cd_cargo                  smallint,
  ds_cargo                  text,
  nr_candidato              integer,
  nm_candidato              text not null,
  nm_urna_candidato         text,
  nm_social_candidato       text,
  tp_agremiacao             text,
  nr_partido                smallint,
  sg_partido                text,
  nm_partido                text,
  sg_federacao              text,
  nm_coligacao              text,
  ds_composicao_coligacao   text,
  ds_situacao_candidatura   text,
  ds_detalhe_situacao_cand  text,
  ds_sit_tot_turno          text,
  sg_uf_nascimento          text,
  dt_nascimento             date,
  nr_idade_data_posse       smallint,
  ds_genero                 text,
  ds_grau_instrucao         text,
  ds_estado_civil           text,
  ds_cor_raca               text,
  ds_ocupacao               text,
  vr_despesa_max_campanha   numeric(16, 2),
  st_reeleicao              text,
  st_declarar_bens          text,
  carga_id                  bigint,
  primary key (ano, sq_candidato)
);
create index candidaturas_uf on public.candidaturas (sg_uf, ano, cd_cargo);
create index candidaturas_ue on public.candidaturas (ano, sg_ue, cd_cargo);

create table public.bens_candidato (
  ano           smallint not null,
  sq_candidato  bigint not null,
  nr_ordem      integer not null,
  sg_uf         char(2) not null,
  sg_ue         text,
  cd_tipo_bem   smallint,
  ds_tipo_bem   text,
  ds_bem        text,
  vr_bem        numeric(16, 2) not null default 0 check (vr_bem >= 0),
  carga_id      bigint,
  primary key (ano, sq_candidato, nr_ordem)
);
create index bens_uf on public.bens_candidato (sg_uf, ano);

create table public.perfil_eleitorado (
  ano                       smallint not null,
  sg_uf                     char(2) not null,
  cd_municipio_tse          integer not null,
  nr_zona                   smallint not null,
  cd_genero                 smallint not null,
  cd_faixa_etaria           integer not null,
  cd_grau_escolaridade      smallint not null,
  ds_genero                 text,
  ds_faixa_etaria           text,
  ds_grau_escolaridade      text,
  qt_eleitores              integer not null check (qt_eleitores >= 0),
  qt_eleitores_biometria    integer,
  qt_eleitores_deficiencia  integer,
  carga_id                  bigint,
  primary key (ano, sg_uf, cd_municipio_tse, nr_zona, cd_genero, cd_faixa_etaria, cd_grau_escolaridade)
) partition by list (ano);

create table public.perfil_comparecimento (
  ano                   smallint not null,
  nr_turno              smallint not null,
  sg_uf                 char(2) not null,
  cd_municipio_tse      integer not null,
  nr_zona               smallint not null,
  cd_genero             smallint not null,
  cd_faixa_etaria       integer not null,
  cd_grau_escolaridade  smallint not null,
  ds_genero             text,
  ds_faixa_etaria       text,
  ds_grau_escolaridade  text,
  qt_aptos              integer not null check (qt_aptos >= 0),
  qt_comparecimento     integer not null check (qt_comparecimento >= 0),
  qt_abstencao          integer not null check (qt_abstencao >= 0),
  carga_id              bigint,
  primary key (ano, nr_turno, sg_uf, cd_municipio_tse, nr_zona, cd_genero, cd_faixa_etaria, cd_grau_escolaridade)
) partition by list (ano);

do $$
declare
  v_ano int;
  v_tab text;
begin
  for v_ano in 2012..2030 loop
    foreach v_tab in array array['perfil_eleitorado', 'perfil_comparecimento'] loop
      execute format('create table public.%I partition of public.%I for values in (%s)',
                     v_tab || '_' || v_ano, v_tab, v_ano);
    end loop;
  end loop;
end;
$$;
create index perfil_eleitorado_mun on public.perfil_eleitorado (cd_municipio_tse, ano);
create index perfil_comparec_mun on public.perfil_comparecimento (cd_municipio_tse, ano, nr_turno);

create table public.pesquisas_eleitorais (
  ano                      smallint not null,
  nr_protocolo_registro    text not null,
  sg_uf                    char(2) not null,         -- 'BR' para pesquisas nacionais
  sg_ue                    text,
  nm_ue                    text,
  ds_cargo                 text,
  dt_registro              date,
  st_pesquisa_propria      text,
  nr_cnpj_empresa          text,
  nm_empresa               text,
  nm_empresa_fantasia      text,
  dt_inicio_pesquisa       date,
  dt_fim_pesquisa          date,
  dt_divulgacao            date,
  qt_entrevistado          integer,
  vr_pesquisa              numeric(16, 2),
  nm_estatistico_resp      text,
  ds_metodologia_pesquisa  text,
  ds_plano_amostral        text,
  carga_id                 bigint,
  primary key (ano, nr_protocolo_registro)
);
create index pesquisas_uf on public.pesquisas_eleitorais (sg_uf, ano);

-- Privilégios e RLS (mesmo modelo das tabelas de votos).
revoke all on public.candidaturas, public.bens_candidato, public.perfil_eleitorado,
              public.perfil_comparecimento, public.pesquisas_eleitorais from anon, authenticated;
grant select on public.candidaturas, public.bens_candidato, public.perfil_eleitorado,
                public.perfil_comparecimento, public.pesquisas_eleitorais to authenticated;

do $$
declare
  r record;
begin
  for r in select c.relname from pg_inherits i
             join pg_class c on c.oid = i.inhrelid
             join pg_class p on p.oid = i.inhparent
             join pg_namespace n on n.oid = c.relnamespace
            where n.nspname = 'public' and c.relkind = 'r'
              and p.relname in ('perfil_eleitorado', 'perfil_comparecimento') loop
    execute format('revoke all on public.%I from anon, authenticated', r.relname);
    execute format('alter table public.%I enable row level security', r.relname);
  end loop;
end;
$$;

alter table public.candidaturas enable row level security;
alter table public.bens_candidato enable row level security;
alter table public.perfil_eleitorado enable row level security;
alter table public.perfil_comparecimento enable row level security;
alter table public.pesquisas_eleitorais enable row level security;

-- Candidaturas, bens e pesquisas: da UF do usuário e nacionais ('BR').
create policy candidaturas_uf on public.candidaturas for select to authenticated
  using ((select private.is_admin())
         or ((select private.current_uf()) is not null
             and (sg_uf = (select private.current_uf()) or sg_uf = 'BR')));
create policy bens_uf on public.bens_candidato for select to authenticated
  using ((select private.is_admin())
         or ((select private.current_uf()) is not null
             and (sg_uf = (select private.current_uf()) or sg_uf = 'BR')));
create policy pesquisas_uf on public.pesquisas_eleitorais for select to authenticated
  using ((select private.is_admin())
         or ((select private.current_uf()) is not null
             and (sg_uf = (select private.current_uf()) or sg_uf = 'BR')));
-- Eleitorado e comparecimento: só a UF do usuário.
create policy perfil_eleitorado_uf on public.perfil_eleitorado for select to authenticated
  using (sg_uf = (select private.current_uf()) or (select private.is_admin()));
create policy perfil_comparec_uf on public.perfil_comparecimento for select to authenticated
  using (sg_uf = (select private.current_uf()) or (select private.is_admin()));
