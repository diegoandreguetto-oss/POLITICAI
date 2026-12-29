-- Detalhamento candidato > município > bairro > local de votação > seção, e fotos de candidatos.
--
-- Votos por seção em formato COMPACTO: uma linha por candidato/município/zona/turno, com as
-- seções e os votos em vetores paralelos. São os mesmos números do arquivo do TSE, ocupando
-- muito menos disco do que uma linha por seção.

create table public.votos_secao_cand (
  ano               smallint not null,
  cd_eleicao        integer not null,
  nr_turno          smallint not null check (nr_turno in (1, 2)),
  sg_uf             char(2) not null,
  cd_municipio_tse  integer not null,
  nr_zona           smallint not null,
  cd_cargo          smallint not null,
  nr_votavel        integer not null,            -- candidato, partido (legenda), 95 branco, 96 nulo
  sq_candidato      bigint not null default 0,   -- 0: não informado pelo TSE (2012, 2014, legenda, branco, nulo)
  qt_votos          integer not null check (qt_votos >= 0),
  secoes            smallint[] not null,
  votos             smallint[] not null,
  carga_id          bigint,
  check (cardinality(secoes) = cardinality(votos)),
  primary key (ano, cd_eleicao, nr_turno, sg_uf, cd_municipio_tse, nr_zona, cd_cargo, nr_votavel, sq_candidato)
) partition by list (ano);

-- Totais do cargo em cada seção (denominador dos percentuais).
create table public.totais_secao (
  ano               smallint not null,
  cd_eleicao        integer not null,
  nr_turno          smallint not null,
  sg_uf             char(2) not null,
  cd_municipio_tse  integer not null,
  nr_zona           smallint not null,
  cd_cargo          smallint not null,
  secoes            smallint[] not null,
  nominais          smallint[] not null,
  legenda           smallint[] not null,
  brancos           smallint[] not null,
  nulos             smallint[] not null,
  carga_id          bigint,
  primary key (ano, cd_eleicao, nr_turno, sg_uf, cd_municipio_tse, nr_zona, cd_cargo)
) partition by list (ano);

-- Cadastro oficial dos locais de votação de cada eleição. O bairro é o do ENDEREÇO DO LOCAL
-- (campo NM_BAIRRO do TSE), não o de residência dos eleitores.
create table public.locais_votacao (
  ano               smallint not null,
  nr_turno          smallint not null,
  sg_uf             char(2) not null,
  cd_municipio_tse  integer not null,
  nr_zona           smallint not null,
  nr_local          integer not null,
  ordem             smallint not null default 1,  -- >1 quando o TSE usa o mesmo número para dois endereços
  nm_local          text,
  ds_endereco       text,
  nm_bairro         text,
  bairro_chave      text,                         -- sem acento, para juntar grafias ("Guaíra"/"GUAIRA")
  nr_cep            text,
  latitude          double precision,
  longitude         double precision,
  secoes            smallint[] not null,
  aptos             smallint[] not null,
  qt_eleitores      integer not null,
  carga_id          bigint,
  check (cardinality(secoes) = cardinality(aptos)),
  primary key (ano, sg_uf, cd_municipio_tse, nr_turno, nr_zona, nr_local, ordem)
) partition by list (ano);

-- Fotos oficiais da urna (161x225), recomprimidas em WebP.
create table public.fotos_candidato (
  ano           smallint not null,
  sq_candidato  bigint not null,
  sg_uf         char(2) not null,   -- 'BR' para presidente
  foto          bytea not null,
  carga_id      bigint,
  primary key (ano, sq_candidato)
);
alter table public.fotos_candidato alter column foto set storage external;  -- já comprimida
create index fotos_candidato_uf on public.fotos_candidato (sg_uf, ano);

do $$
declare
  v_ano int;
  v_tab text;
begin
  for v_ano in 2012..2030 loop
    foreach v_tab in array array['votos_secao_cand', 'totais_secao', 'locais_votacao'] loop
      execute format('create table public.%I partition of public.%I for values in (%s)',
                     v_tab || '_' || v_ano, v_tab, v_ano);
      execute format('revoke all on public.%I from anon, authenticated', v_tab || '_' || v_ano);
      execute format('alter table public.%I enable row level security', v_tab || '_' || v_ano);
    end loop;
  end loop;
end;
$$;
create index votos_secao_cand_numero on public.votos_secao_cand (sg_uf, ano, cd_cargo, nr_votavel);

-- Substitui a tabela antiga (uma linha por seção). Se já havia dados, eles são recarregados
-- pela ingestão: python -m ingestion tse --conjunto votacao_secao ...
drop table public.votos_secao;
update public.ingestao_cargas set status = 'substituida'
 where conjunto = 'votacao_secao' and status = 'concluida';

revoke all on public.votos_secao_cand, public.totais_secao, public.locais_votacao, public.fotos_candidato
  from anon, authenticated;
grant select on public.votos_secao_cand, public.totais_secao, public.locais_votacao, public.fotos_candidato
  to authenticated;
alter table public.votos_secao_cand enable row level security;
alter table public.totais_secao enable row level security;
alter table public.locais_votacao enable row level security;
alter table public.fotos_candidato enable row level security;

create policy votos_secao_cand_uf on public.votos_secao_cand for select to authenticated
  using (sg_uf = (select private.current_uf()) or (select private.is_admin()));
create policy totais_secao_uf on public.totais_secao for select to authenticated
  using (sg_uf = (select private.current_uf()) or (select private.is_admin()));
create policy locais_votacao_uf on public.locais_votacao for select to authenticated
  using (sg_uf = (select private.current_uf()) or (select private.is_admin()));
create policy fotos_candidato_uf on public.fotos_candidato for select to authenticated
  using ((select private.is_admin())
         or ((select private.current_uf()) is not null
             and (sg_uf = (select private.current_uf()) or sg_uf = 'BR')));
