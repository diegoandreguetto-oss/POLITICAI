"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Protegido } from "@/components/Sessao";
import { Detalhamento } from "@/components/Detalhamento";
import { Ficha } from "@/components/Ficha";
import { Foto, useFotos } from "@/components/Foto";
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
  const [ficha, setFicha] = useState<any>(null);
  const [turno, setTurno] = useState(1);
  const [erro, setErro] = useState<string | null>(null);
  const fotos = useFotos(ano, sq ? [sq] : [], uf);

  useEffect(() => {
    if (!ano || !sq) return setErro("Candidato não informado.");
    const base = `/candidatos/${encodeURIComponent(ano)}/${encodeURIComponent(sq)}`;
    apiGet(base, { uf }).then((r) => {
      setD(r);
      if (r.turnos.length && !r.turnos.some((t: any) => t.nr_turno === 1)) setTurno(r.turnos[0].nr_turno);
    }).catch((e) => setErro(e.message));
    apiGet(`${base}/ficha`, { uf }).then(setFicha).catch((e) => setErro(e.message));
  }, [ano, sq, uf]);

  if (!d) return erro ? <p className="erro" role="alert">{erro}</p> : <p>Carregando…</p>;
  const c = d.candidato;
  const municipios = d.municipios.filter((m: any) => m.nr_turno === turno);
  const nomes = new Map<number, string>(d.municipios.map((m: any) => [m.cd_municipio_tse, m.municipio]));
  const exportar = (formato: string) =>
    baixarRelatorio("candidato", { ano: c.ano, sq_candidato: c.sq_candidato, uf, formato }).catch((e) => setErro(e.message));
  const porPct = [...municipios].sort((a: any, b: any) => Number(b.pct_votos_nominais) - Number(a.pct_votos_nominais));

  return (
    <>
      {erro && <p className="erro" role="alert">{erro}</p>}
      <div className="cartao perfil">
        <Foto src={fotos[String(c.sq_candidato)]} nome={c.nm_urna_candidato} grande />
        <div className="perfil-dados">
          <h1>{c.nm_urna_candidato}</h1>
          <p><b>{c.ds_cargo}</b> · {c.sg_partido} · número {c.nr_candidato}</p>
          <p className="pequeno">{c.ds_eleicao} ({c.ano}) · {c.nm_ue || c.sg_ue}</p>
          <div className="kpis">
            {d.turnos.map((t: any) => (
              <div className="kpi" key={t.nr_turno}>
                <span className="pequeno">{t.nr_turno}º turno, votos em {d.escopo_uf}</span>
                <b>{fmt(t.votos)}</b>
                <span className="pequeno">{[t.pct_votos_nominais !== null && `${fmt(t.pct_votos_nominais)}% dos nominais`, t.situacao].filter(Boolean).join(" · ")}</span>
              </div>
            ))}
          </div>
          {d.votos_nao_computados && <p className="aviso">Estes votos foram digitados nas urnas, mas não entram no resultado oficial do TSE. É o que ocorre com candidatura indeferida ou cassada.</p>}
          {!d.turnos.length && <p>Sem votos registrados na sua UF para este candidato.</p>}
        </div>
      </div>
      {d.turnos.length > 1 && (
        <div className="abas" role="group" aria-label="Turno">
          {d.turnos.map((t: any) => (
            <button key={t.nr_turno} aria-pressed={turno === t.nr_turno} onClick={() => setTurno(t.nr_turno)}>{t.nr_turno}º turno</button>
          ))}
        </div>
      )}
      {d.turnos.length > 0 && (
        <Detalhamento key={turno} ctx={{ ano: c.ano, sq: c.sq_candidato, turno, uf }} municipios={municipios} />
      )}
      {ficha && <Ficha d={ficha} />}
      <div className="cartao">
        <h2>Resumo e relatórios</h2>
        {porPct.length > 1 && (
          <p>Melhor desempenho percentual: {porPct[0].municipio}; pior: {porPct[porPct.length - 1].municipio}.</p>
        )}
        <div className="linha"><span>Votos por município:</span>{["csv", "xlsx", "pdf"].map((f) => <button key={f} className="secundario" onClick={() => exportar(f)}>{f.toUpperCase()}</button>)}</div>
        <p className="pequeno">{d.observacao}</p>
        <details>
          <summary>Votos por zona eleitoral ({turno}º turno)</summary>
          <div className="tabela-wrap"><table>
            <thead><tr><th>Município</th><th>Zona</th><th className="num">Votos</th></tr></thead>
            <tbody>{d.zonas.filter((z: any) => z.nr_turno === turno).map((z: any) => (
              <tr key={`${z.cd_municipio_tse}-${z.nr_zona}`}><td>{nomes.get(z.cd_municipio_tse) || z.cd_municipio_tse}</td><td>{z.nr_zona}</td><td className="num">{fmt(z.votos)}</td></tr>))}
            </tbody></table></div>
        </details>
      </div>
    </>
  );
}
