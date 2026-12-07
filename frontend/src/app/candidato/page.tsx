"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Protegido } from "@/components/Sessao";
import { apiGet, baixarRelatorio, fmt } from "@/lib/api";

export default function PaginaCandidato() {
  return (
    <Protegido>
      <Suspense fallback={<p>Carregando…</p>}>
        <Conteudo />
      </Suspense>
    </Protegido>
  );
}

function Conteudo() {
  const sp = useSearchParams();
  const ano = sp.get("ano");
  const sq = sp.get("sq");
  const uf = sp.get("uf") || undefined;
  const [d, setD] = useState<any>(null);
  const [erro, setErro] = useState<string | null>(null);

  useEffect(() => {
    if (!ano || !sq) return setErro("Candidato não informado.");
    apiGet(`/candidatos/${encodeURIComponent(ano)}/${encodeURIComponent(sq)}`, { uf })
      .then(setD).catch((e) => setErro(e.message));
  }, [ano, sq, uf]);

  if (erro) return <p className="erro" role="alert">{erro}</p>;
  if (!d) return <p>Carregando…</p>;
  const c = d.candidato;
  const municipios = d.municipios.filter((m: any) => m.nr_turno === 1);
  const max = Math.max(1, ...municipios.map((m: any) => Number(m.votos)));
  const exportar = (formato: string) =>
    baixarRelatorio("candidato", { ano: c.ano, sq_candidato: c.sq_candidato, uf, formato }).catch((e) => setErro(e.message));
  const porPct = [...municipios].sort((a: any, b: any) => Number(b.pct_votos_nominais) - Number(a.pct_votos_nominais));

  return (
    <>
      <h1>{c.nm_urna_candidato} <span className="pequeno">({c.sg_partido} {c.nr_candidato})</span></h1>
      <div className="cartao">
        <p><b>{c.ds_cargo}</b> — {c.ds_eleicao} ({c.ano}) — {c.nm_ue || c.sg_ue}</p>
        <p className="pequeno">Nome completo: {c.nm_candidato}. Situação da candidatura: {c.ds_situacao_candidatura || "–"}.</p>
        <div className="kpis">
          {d.turnos.map((t: any) => (
            <div className="kpi" key={t.nr_turno}>
              <span className="pequeno">{t.nr_turno}º turno — votos na UF {d.escopo_uf}</span>
              <b>{fmt(t.votos)}</b>
              <span className="pequeno">{t.pct_votos_nominais ?? "–"}% dos nominais · {t.situacao || ""}</span>
            </div>
          ))}
        </div>
        {!d.turnos.length && <p>Sem votos registrados na sua UF para este candidato.</p>}
        <p className="pequeno">{d.observacao}</p>
        <div className="linha">{["csv", "xlsx", "pdf"].map((f) => <button key={f} className="secundario" onClick={() => exportar(f)}>{f.toUpperCase()}</button>)}</div>
      </div>
      <div className="cartao">
        <h2>Distribuição por município (1º turno)</h2>
        <div className="tabela-wrap"><table>
          <thead><tr><th>Município</th><th className="num">Votos</th><th className="num">% nominais</th><th style={{ width: 200 }}></th></tr></thead>
          <tbody>{municipios.map((m: any) => (
            <tr key={m.cd_municipio_tse}><td>{m.municipio || m.cd_municipio_tse}</td><td className="num">{fmt(m.votos)}</td>
              <td className="num">{m.pct_votos_nominais ?? "–"}</td>
              <td><div className="barra" style={{ width: `${(100 * Number(m.votos)) / max}%` }} /></td></tr>))}
          </tbody></table></div>
        {porPct.length > 1 && (
          <p className="pequeno">Melhor desempenho percentual: {porPct[0].municipio}; pior: {porPct[porPct.length - 1].municipio}.</p>
        )}
      </div>
      <div className="cartao">
        <h2>Por zona eleitoral</h2>
        <div className="tabela-wrap"><table>
          <thead><tr><th>Turno</th><th>Município (código TSE)</th><th>Zona</th><th className="num">Votos</th></tr></thead>
          <tbody>{d.zonas.map((z: any) => (
            <tr key={`${z.nr_turno}-${z.cd_municipio_tse}-${z.nr_zona}`}><td>{z.nr_turno}</td><td>{z.cd_municipio_tse}</td><td>{z.nr_zona}</td><td className="num">{fmt(z.votos)}</td></tr>))}
          </tbody></table></div>
      </div>
    </>
  );
}
