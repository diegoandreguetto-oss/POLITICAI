-- POLITIC AI - 0300 território (IBGE/TSE), dados eleitorais nacionais e controle de cargas.
-- Base nacional única (27 UFs, eleições a partir de 2012). Cada linha de voto carrega a UF
-- onde o voto foi apurado; o RLS libera apenas a UF do usuário (admin vê tudo).
-- 'ZZ' = votos no exterior (somente presidente): visíveis só para administradores.

-- ---------------------------------------------------------------------------
-- Território
-- ---------------------------------------------------------------------------
create table public.municipios_ibge (
  codigo_ibge   integer primary key check (codigo_ibge between 1100000 and 5399999),
  nome          text not null,
  uf            char(2) not null references public.ufs (sigla),
  atualizado_em timestamptz not null default now()
);
create index municipios_ibge_uf on public.municipios_ibge (uf);

-- Municípios no código próprio do TSE (CD_MUNICIPIO), com vínculo ao IBGE quando verificado.
create table public.municipios_tse (
  cd_municipio_tse  integer primary key,
  uf                char(2) not null,
  nome              text not null,
  codigo_ibge       integer references public.municipios_ibge (codigo_ibge),
  vinculo_metodo    text check (vinculo_metodo in ('nome_uf_exato', 'manual')),
  atualizado_em     timestamptz not null default now()
);
create index municipios_tse_uf on public.municipios_tse (uf);

-- ---------------------------------------------------------------------------
-- Dimensões eleitorais
-- ---------------------------------------------------------------------------
create table public.eleicoes (
  ano              smallint not null check (ano between 2012 and 2100),
  cd_eleicao       integer not null,
  ds_eleicao       text not null,
  cd_tipo_eleicao  smallint,
  nm_tipo_eleicao  text,
  tp_abrangencia   text,
  dt_eleicao       date,
  primary key (ano, cd_eleicao)
);

create table public.cargos (
  cd_cargo  smallint primary key,
  ds_cargo  text not null,
  sistema   text not null check (sistema in ('majoritario', 'proporcional'))
);
insert into public.cargos (cd_cargo, ds_cargo, sistema) values
  (1, 'Presidente', 'majoritario'),
  (3, 'Governador', 'majoritario'),
  (5, 'Senador', 'majoritario'),
  (6, 'Deputado Federal', 'proporcional'),
  (7, 'Deputado Estadual', 'proporcional'),
  (8, 'Deputado Distrital', 'proporcional'),
  (11, 'Prefeito', 'majoritario'),
  (13, 'Vereador', 'proporcional');

create table public.candidatos (
  ano                     smallint not null,
  sq_candidato            bigint not null,
  cd_eleicao              integer not null,
  sg_uf                   char(2) not null,      -- 'BR' para presidente
  sg_ue                   text not null,         -- unidade eleitoral (UF, município ou BR)
  nm_ue                   text,
  cd_cargo                smallint not null references public.cargos (cd_cargo),
  nr_candidato            integer not null,
  nm_candidato            text not null,
  nm_urna_candidato       text,
  nm_social_candidato     text,
  nr_partido              smallint,
  sg_partido              text,
  nm_partido              text,
  ds_situacao_candidatura text,
  nm_busca                text not null,         -- nome normalizado (sem acento, minúsculo)
  carga_id                bigint,
  primary key (ano, sq_candidato),
  foreign key (ano, cd_eleicao) references public.eleicoes (ano, cd_eleicao)
);
create index candidatos_uf_ano_cargo on public.candidatos (sg_uf, ano, cd_cargo);
create index candidatos_numero on public.candidatos (ano, nr_candidato);
create index candidatos_partido on public.candidatos (ano, sg_partido);
create index candidatos_busca_trgm on public.candidatos using gin (nm_busca extensions.gin_trgm_ops);

-- ---------------------------------------------------------------------------
-- Fatos (particionados por ano)
-- ---------------------------------------------------------------------------
-- Votação nominal por candidato, município e zona.
create table public.votos_candidato_munzona (
  ano                smallint not null,
  cd_eleicao         integer not null,
  nr_turno           smallint not null check (nr_turno in (1, 2)),
  sg_uf              char(2) not null,
  cd_municipio_tse   integer not null,
  nr_zona            smallint not null,
  cd_cargo           smallint not null,
  sq_candidato       bigint not null,
  qt_votos_nominais  integer not null check (qt_votos_nominais >= 0),
  ds_sit_tot_turno   text,
  carga_id           bigint,
  primary key (ano, cd_eleicao, nr_turno, sg_uf, cd_municipio_tse, nr_zona, cd_cargo, sq_candidato)
) partition by list (ano);

-- Votação em partido (legenda) por município e zona.
create table public.votos_partido_munzona (
  ano                smallint not null,
  cd_eleicao         integer not null,
  nr_turno           smallint not null,
  sg_uf              char(2) not null,
  cd_municipio_tse   integer not null,
  nr_zona            smallint not null,
  cd_cargo           smallint not null,
  nr_partido         smallint not null,
  sg_partido         text,
  qt_votos_legenda   integer not null default 0 check (qt_votos_legenda >= 0),
  qt_votos_nominais  integer,
  carga_id           bigint,
  primary key (ano, cd_eleicao, nr_turno, sg_uf, cd_municipio_tse, nr_zona, cd_cargo, nr_partido)
) partition by list (ano);

-- Totais de comparecimento, brancos e nulos por município e zona.
create table public.detalhe_votacao_munzona (
  ano                 smallint not null,
  cd_eleicao          integer not null,
  nr_turno            smallint not null,
  sg_uf               char(2) not null,
  cd_municipio_tse    integer not null,
  nr_zona             smallint not null,
  cd_cargo            smallint not null,
  qt_aptos            integer,
  qt_comparecimento   integer,
  qt_abstencoes       integer,
  qt_votos_nominais   integer,
  qt_votos_legenda    integer,
  qt_votos_brancos    integer,
  qt_votos_nulos      integer,
  carga_id            bigint,
  primary key (ano, cd_eleicao, nr_turno, sg_uf, cd_municipio_tse, nr_zona, cd_cargo)
) partition by list (ano);

-- Votação por seção (opcional por UF/ano: volume muito grande).
create table public.votos_secao (
  ano               smallint not null,
  cd_eleicao        integer not null,
  nr_turno          smallint not null,
  sg_uf             char(2) not null,
  cd_municipio_tse  integer not null,
  nr_zona           smallint not null,
  nr_secao          integer not null,
  nr_local_votacao  integer,
  cd_cargo          smallint not null,
  nr_votavel        integer not null,   -- candidato, partido (legenda), 95 branco, 96 nulo
  qt_votos          integer not null check (qt_votos >= 0),
  carga_id          bigint,
  primary key (ano, cd_eleicao, nr_turno, sg_uf, cd_municipio_tse, nr_zona, nr_secao, cd_cargo, nr_votavel)
) partition by list (ano);

do $$
declare
  v_ano int;
  v_tab text;
begin
  for v_ano in 2012..2030 loop
    foreach v_tab in array array['votos_candidato_munzona', 'votos_partido_munzona',
                                 'detalhe_votacao_munzona', 'votos_secao'] loop
      execute format('create table public.%I partition of public.%I for values in (%s)',
                     v_tab || '_' || v_ano, v_tab, v_ano);
    end loop;
  end loop;
end;
$$;

create index votos_cand_uf_cargo on public.votos_candidato_munzona (sg_uf, ano, cd_cargo, nr_turno);
create index votos_cand_candidato on public.votos_candidato_munzona (ano, sq_candidato);
create index votos_cand_municipio on public.votos_candidato_munzona (cd_municipio_tse, ano, cd_cargo);
create index votos_part_uf_cargo on public.votos_partido_munzona (sg_uf, ano, cd_cargo, nr_turno);
create index detalhe_uf_cargo on public.detalhe_votacao_munzona (sg_uf, ano, cd_cargo, nr_turno);
create index votos_secao_uf on public.votos_secao (sg_uf, ano, cd_cargo, nr_turno, cd_municipio_tse);

-- ---------------------------------------------------------------------------
-- Controle de cargas (manifesto, reconciliação e quarentena)
-- ---------------------------------------------------------------------------
create table public.ingestao_cargas (
  id                  bigint generated always as identity primary key,
  fonte               text not null check (fonte in ('TSE', 'IBGE')),
  conjunto            text not null,      -- ex.: votacao_candidato_munzona
  ano                 smallint,
  uf                  char(2),
  url                 text not null,
  sha256              text,
  bytes               bigint,
  arquivo             text,               -- nome do CSV dentro do ZIP
  status              text not null default 'iniciada'
                      check (status in ('iniciada', 'concluida', 'falhou', 'substituida')),
  linhas_lidas        bigint not null default 0,
  linhas_carregadas   bigint not null default 0,
  linhas_quarentena   bigint not null default 0,
  total_votos_arquivo bigint,
  total_votos_banco   bigint,
  reconciliado        boolean,
  erro                text,
  iniciada_em         timestamptz not null default now(),
  concluida_em        timestamptz
);
create index ingestao_cargas_conjunto on public.ingestao_cargas (conjunto, ano, uf, status);

create table public.ingestao_quarentena (
  id        bigint generated always as identity primary key,
  carga_id  bigint not null references public.ingestao_cargas (id) on delete cascade,
  linha     bigint not null,
  motivo    text not null,
  conteudo  jsonb not null
);

-- ---------------------------------------------------------------------------
-- Privilégios e RLS
-- ---------------------------------------------------------------------------
revoke all on public.municipios_ibge, public.municipios_tse, public.eleicoes, public.cargos,
              public.candidatos, public.votos_candidato_munzona, public.votos_partido_munzona,
              public.detalhe_votacao_munzona, public.votos_secao, public.ingestao_cargas,
              public.ingestao_quarentena
  from anon, authenticated;

grant select on public.municipios_ibge, public.municipios_tse, public.eleicoes, public.cargos,
                public.candidatos, public.votos_candidato_munzona, public.votos_partido_munzona,
                public.detalhe_votacao_munzona, public.votos_secao, public.ingestao_cargas,
                public.ingestao_quarentena
  to authenticated;

-- Partições: sem acesso direto (o acesso passa pela tabela-mãe, que tem RLS).
do $$
declare
  r record;
begin
  for r in select c.relname from pg_inherits i
             join pg_class c on c.oid = i.inhrelid
             join pg_namespace n on n.oid = c.relnamespace
            where n.nspname = 'public' and c.relkind = 'r' loop
    execute format('revoke all on public.%I from anon, authenticated', r.relname);
    execute format('alter table public.%I enable row level security', r.relname);
  end loop;
end;
$$;

do $$
declare
  v_tab text;
begin
  foreach v_tab in array array['municipios_ibge', 'municipios_tse', 'eleicoes', 'cargos', 'candidatos',
                               'votos_candidato_munzona', 'votos_partido_munzona',
                               'detalhe_votacao_munzona', 'votos_secao',
                               'ingestao_cargas', 'ingestao_quarentena'] loop
    execute format('alter table public.%I enable row level security', v_tab);
  end loop;
end;
$$;

-- Metadados (eleições e cargos) são visíveis a usuários com UF confirmada e a administradores.
create policy eleicoes_leitura on public.eleicoes for select to authenticated
  using ((select private.current_uf()) is not null or (select private.is_admin()));
create policy cargos_leitura on public.cargos for select to authenticated
  using ((select private.current_uf()) is not null or (select private.is_admin()));

create policy municipios_ibge_uf on public.municipios_ibge for select to authenticated
  using (uf = (select private.current_uf()) or (select private.is_admin()));
create policy municipios_tse_uf on public.municipios_tse for select to authenticated
  using (uf = (select private.current_uf()) or (select private.is_admin()));

-- Candidatos da própria UF e candidatos nacionais (presidente, sg_uf = 'BR').
-- Os VOTOS de candidatos nacionais continuam restritos à UF do usuário.
create policy candidatos_uf on public.candidatos for select to authenticated
  using (
    (select private.is_admin())
    or ((select private.current_uf()) is not null
        and (sg_uf = (select private.current_uf()) or sg_uf = 'BR'))
  );

create policy votos_cand_uf on public.votos_candidato_munzona for select to authenticated
  using (sg_uf = (select private.current_uf()) or (select private.is_admin()));
create policy votos_part_uf on public.votos_partido_munzona for select to authenticated
  using (sg_uf = (select private.current_uf()) or (select private.is_admin()));
create policy detalhe_uf on public.detalhe_votacao_munzona for select to authenticated
  using (sg_uf = (select private.current_uf()) or (select private.is_admin()));
create policy votos_secao_uf on public.votos_secao for select to authenticated
  using (sg_uf = (select private.current_uf()) or (select private.is_admin()));

create policy cargas_admin on public.ingestao_cargas for select to authenticated
  using ((select private.is_admin()));
create policy quarentena_admin on public.ingestao_quarentena for select to authenticated
  using ((select private.is_admin()));
