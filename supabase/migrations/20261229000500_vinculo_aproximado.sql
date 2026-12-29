-- Vínculo TSE -> IBGE: aceita também o método aproximado (apóstrofo e letras dobradas),
-- usado quando a grafia do TSE difere da do IBGE (ex.: "DIAMANTE D OESTE" x "Diamante D'Oeste",
-- "MUNHOZ DE MELLO" x "Munhoz de Melo"). Só se aplica quando o resultado é único na UF.
alter table public.municipios_tse drop constraint if exists municipios_tse_vinculo_metodo_check;
alter table public.municipios_tse add constraint municipios_tse_vinculo_metodo_check
  check (vinculo_metodo in ('nome_uf_exato', 'nome_uf_aproximado', 'manual'));
