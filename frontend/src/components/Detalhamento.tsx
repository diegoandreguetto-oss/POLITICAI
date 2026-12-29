"use client";

import { ReactNode, useEffect, useState } from "react";
import { apiGet, baixarRelatorio, fmt } from "@/lib/api";

type Contexto = { ano: number; sq: number; turno: number; uf?: string };
type Medidas = { votos: number; pct_votos_nominais: string | number | null };
type Nivel = "bairro" | "local" | "secao";

const pct = (v: string | number | null | undefined) =>
  v === null || v === undefined ? "–" : `${Number(v).toLocaleString("pt-BR", { minimumFractionDigits: 2 })}%`;

const PASSO = 50;

/** Votos do candidato: município > bairro > local de votação > seção, abertos sob demanda. */
export function Detalhamento({ ctx, municipios }: { ctx: Contexto; municipios: any[] }) {
  const [filtro, setFiltro] = useState("");
  const [limite, setLimite] = useState(PASSO);
  const [erro, setErro] = useState<string | null>(null);
  const semAcento = (s: string) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const visiveis = municipios.filter((m) => semAcento(m.municipio || "").includes(semAcento(filtro)));
  const max = Math.max(1, ...municipios.map((m) => Number(m.votos)));

  return (
    <div className="cartao">
      <h2>Votos por município, bairro, local e seção</h2>
      <p className="pequeno">Toque em uma linha para abrir o nível seguinte.</p>
      {municipios.length > 10 && (
        <div className="filtro"><label htmlFor="filtro-mun">Procurar município</label>
          <input id="filtro-mun" value={filtro} onChange={(e) => { setFiltro(e.target.value); setLimite(PASSO); }} /></div>
      )}
      {erro && <p className="erro" role="alert">{erro}</p>}
      <ul className="arvore">
        {visiveis.slice(0, limite).map((m) => (
          <Ramo key={m.cd_municipio_tse} titulo={m.municipio || `Código ${m.cd_municipio_tse}`} tipo="Município" medidas={m} max={max}
            abertoInicial={municipios.length === 1}>
            <Exportar ctx={ctx} municipio={m.cd_municipio_tse} aoErrar={setErro} />
            <Filhos ctx={ctx} nivel="bairro" params={{ cd_municipio: m.cd_municipio_tse }} />
          </Ramo>
        ))}
      </ul>
      {!visiveis.length && <p>{municipios.length ? "Nenhum município com esse nome." : "Sem votos neste turno."}</p>}
      {visiveis.length > limite && (
        <button className="secundario" onClick={() => setLimite(limite + PASSO)}>Mostrar mais ({fmt(visiveis.length - limite)} restantes)</button>
      )}
    </div>
  );
}

function Ramo({ titulo, tipo, detalhe, medidas, max, abertoInicial = false, children }: {
  titulo: string; tipo: string; detalhe?: ReactNode; medidas: Medidas; max: number; abertoInicial?: boolean; children?: ReactNode;
}) {
  const [aberto, setAberto] = useState(abertoInicial);
  const conteudo = (
    <>
      <span className="ramo-nome">
        {children !== undefined && <span className="seta" aria-hidden="true">{aberto ? "▾" : "▸"}</span>}
        <span><b>{titulo}</b><span className="pequeno ramo-tipo">{tipo}{detalhe ? <> · {detalhe}</> : null}</span></span>
      </span>
      <span className="ramo-barra" aria-hidden="true"><span className="barra" style={{ width: `${(100 * Number(medidas.votos)) / max}%` }} /></span>
      <span className="ramo-num"><b>{fmt(medidas.votos)}</b><span className="pequeno">{pct(medidas.pct_votos_nominais)}</span></span>
    </>
  );
  return (
    <li>
      {children !== undefined
        ? <button type="button" className="ramo" aria-expanded={aberto} onClick={() => setAberto(!aberto)}>{conteudo}</button>
        : <div className="ramo">{conteudo}</div>}
      {aberto && children !== undefined && <div className="ramo-filhos">{children}</div>}
    </li>
  );
}

function Filhos({ ctx, nivel, params }: { ctx: Contexto; nivel: Nivel; params: Record<string, string | number> }) {
  const [d, setD] = useState<any>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [limite, setLimite] = useState(PASSO);
  const chave = JSON.stringify(params);
  useEffect(() => {
    let ativo = true;
    setD(null);
    setErro(null);
    apiGet(`/candidatos/${ctx.ano}/${ctx.sq}/detalhe`, { uf: ctx.uf, turno: ctx.turno, nivel, ...JSON.parse(chave) })
      .then((r) => ativo && setD(r)).catch((e) => ativo && setErro(e.message));
    return () => { ativo = false; };
  }, [ctx.ano, ctx.sq, ctx.turno, ctx.uf, nivel, chave]);

  if (erro) return <p className="erro" role="alert">{erro}</p>;
  if (!d) return <p className="pequeno" aria-busy="true">Carregando…</p>;
  if (!d.itens.length) return <p className="pequeno">Os votos por seção desta eleição ainda não foram importados.</p>;
  const max = Math.max(1, ...d.itens.map((i: any) => Number(i.votos)));
  const { votos_nas_secoes: soma, votos_oficiais_municipio: oficial } = d.conferencia;
  return (
    <>
      {nivel === "bairro" && oficial !== null && Number(soma) !== Number(oficial) && (
        <p className="aviso">Atenção: as seções somam {fmt(soma)} votos e o total oficial do município é {fmt(oficial)}. Isso costuma ocorrer quando a Justiça Eleitoral anula votos ou refaz a contagem depois da eleição.</p>
      )}
      <ul className="arvore">
        {d.itens.slice(0, limite).map((i: any) => <Item key={idDe(nivel, i)} ctx={ctx} nivel={nivel} i={i} max={max} params={params} />)}
      </ul>
      {d.itens.length > limite && (
        <button className="secundario" onClick={() => setLimite(limite + PASSO)}>Mostrar mais ({fmt(d.itens.length - limite)} restantes)</button>
      )}
      {nivel === "bairro" && <p className="pequeno">{d.observacao}</p>}
    </>
  );
}

const idDe = (nivel: Nivel, i: any) =>
  nivel === "bairro" ? `b${i.bairro_chave}` : nivel === "local" ? `${i.nr_zona}-${i.nr_local}-${i.ordem}` : `${i.nr_zona}-${i.nr_secao}`;

function Item({ ctx, nivel, i, max, params }: { ctx: Contexto; nivel: Nivel; i: any; max: number; params: Record<string, string | number> }) {
  if (nivel === "bairro") {
    const secoes = `${fmt(i.locais)} ${Number(i.locais) === 1 ? "local" : "locais"}, ${fmt(i.secoes)} ${Number(i.secoes) === 1 ? "seção" : "seções"}`;
    return (
      <Ramo titulo={i.bairro || "Bairro não informado pelo TSE"} tipo="Bairro" detalhe={secoes} medidas={i} max={max}>
        <Filhos ctx={ctx} nivel="local" params={{ ...params, bairro: i.bairro_chave }} />
      </Ramo>
    );
  }
  if (nivel === "local") {
    if (i.nr_local === null) {
      return <Ramo titulo="Local não informado pelo TSE" tipo={`Zona ${i.nr_zona}`} medidas={i} max={max} />;
    }
    return (
      <Ramo titulo={i.nm_local || `Local ${i.nr_local}`} tipo={`Local de votação · zona ${i.nr_zona}`} detalhe={i.ds_endereco} medidas={i} max={max}>
        {i.latitude !== null && i.longitude !== null && (
          <p className="pequeno"><a target="_blank" rel="noreferrer"
            href={`https://www.openstreetmap.org/?mlat=${i.latitude}&mlon=${i.longitude}#map=17/${i.latitude}/${i.longitude}`}>Ver no mapa</a></p>
        )}
        <Filhos ctx={ctx} nivel="secao" params={{ ...params, zona: i.nr_zona, nr_local: i.nr_local, ordem: i.ordem }} />
      </Ramo>
    );
  }
  return (
    <Ramo titulo={`Seção ${i.nr_secao}`} tipo={`Zona ${i.nr_zona}`} medidas={i} max={max}
      detalhe={i.aptos ? `${fmt(i.aptos)} eleitores aptos` : undefined} />
  );
}

function Exportar({ ctx, municipio, aoErrar }: { ctx: Contexto; municipio: number; aoErrar: (m: string) => void }) {
  const [nivel, setNivel] = useState<Nivel>("secao");
  const baixar = (formato: string) =>
    baixarRelatorio("detalhe", { ano: ctx.ano, sq_candidato: ctx.sq, turno: ctx.turno, uf: ctx.uf, cd_municipio: municipio, nivel, formato })
      .catch((e) => aoErrar(e.message));
  return (
    <div className="linha exportar">
      <label htmlFor={`nivel-${municipio}`}>Baixar por</label>
      <select id={`nivel-${municipio}`} value={nivel} onChange={(e) => setNivel(e.target.value as Nivel)}>
        <option value="bairro">bairro</option><option value="local">local de votação</option><option value="secao">seção</option>
      </select>
      {["csv", "xlsx", "pdf"].map((f) => <button type="button" className="secundario" key={f} onClick={() => baixar(f)}>{f.toUpperCase()}</button>)}
    </div>
  );
}
