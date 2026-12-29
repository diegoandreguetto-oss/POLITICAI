"use client";

import Link from "next/link";
import { FormEvent, useEffect, useMemo, useState } from "react";
import { Protegido, useMe } from "@/components/Sessao";
import { Foto, useFotos } from "@/components/Foto";
import { apiGet, baixarRelatorio, fmt } from "@/lib/api";

type Aba = "candidatos" | "ranking" | "partidos" | "totais";
const UFS = "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split(" ");

type Eleicao = { ano: number; cd_eleicao: number; ds_eleicao: string; turno2?: number };

/** O TSE usa um código de eleição por turno. Junta os dois turnos da eleição ordinária em um item só. */
function juntarTurnos(lista: any[]): Eleicao[] {
  const saida: Eleicao[] = [];
  const porNome = new Map<string, Eleicao>();
  const emOrdem = [...lista].sort((a, b) =>
    b.ano - a.ano || String(a.dt_eleicao || "").localeCompare(String(b.dt_eleicao || "")) || a.cd_eleicao - b.cd_eleicao);
  for (const e of emOrdem) {
    const chave = `${e.ano}|${String(e.ds_eleicao).toUpperCase()}`;
    const ordinaria = /^elei..o ordin/i.test(e.nm_tipo_eleicao || "");
    const primeira = porNome.get(chave);
    if (ordinaria && primeira && !primeira.turno2) {
      primeira.turno2 = e.cd_eleicao;
      continue;
    }
    const item: Eleicao = { ano: e.ano, cd_eleicao: e.cd_eleicao, ds_eleicao: e.ds_eleicao };
    if (ordinaria) porNome.set(chave, item);
    saida.push(item);
  }
  return saida;
}

export default function Pesquisa() {
  return (
    <Protegido>
      <Conteudo />
    </Protegido>
  );
}

function Conteudo() {
  const me = useMe();
  const [eleicoes, setEleicoes] = useState<Eleicao[]>([]);
  const [cargos, setCargos] = useState<any[]>([]);
  const [municipios, setMunicipios] = useState<any[]>([]);
  const [ufAdmin, setUfAdmin] = useState(me.uf || "SP");
  const [f, setF] = useState({ ano: "", cd_eleicao: "", cd_cargo: "", turno: "1", cd_municipio: "", nome: "", numero: "", partido: "" });
  const [aba, setAba] = useState<Aba>("candidatos");
  const [page, setPage] = useState(1);
  const [dados, setDados] = useState<any>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [carregando, setCarregando] = useState(false);

  const escopo: Record<string, string> = me.admin ? { uf: ufAdmin } : {};

  useEffect(() => {
    Promise.all([apiGet("/eleicoes", escopo), apiGet("/cargos", escopo), apiGet("/municipios", escopo)])
      .then(([lista, c, m]) => {
        const e = juntarTurnos(lista);
        setEleicoes(e);
        setCargos(c);
        setMunicipios(m);
        if (e.length) setF((x) => (x.ano ? x : { ...x, ano: String(e[0].ano), cd_eleicao: String(e[0].cd_eleicao) }));
      })
      .catch((e) => setErro(e.message));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ufAdmin]);

  const anos = useMemo(() => Array.from(new Set(eleicoes.map((e) => e.ano))), [eleicoes]);
  const eleicoesDoAno = eleicoes.filter((e) => String(e.ano) === f.ano);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });

  function params(extra: Record<string, string | number> = {}) {
    const el = eleicoesDoAno.find((e) => String(e.cd_eleicao) === f.cd_eleicao);
    const cd = f.turno === "2" && el?.turno2 ? String(el.turno2) : f.cd_eleicao;
    return { ...escopo, ...f, cd_eleicao: cd, ...extra };
  }

  async function buscar(e?: FormEvent, pagina = 1) {
    e?.preventDefault();
    setErro(null);
    setCarregando(true);
    setPage(pagina);
    try {
      if (aba === "candidatos") setDados(await apiGet("/candidatos", params({ page: pagina, page_size: 50 })));
      else if (aba === "ranking") setDados(await apiGet("/ranking", params({ page: pagina, page_size: 50 })));
      else if (aba === "partidos") setDados(await apiGet("/partidos", params()));
      else setDados(await apiGet("/totais", params()));
    } catch (err: any) {
      setErro(err.message);
      setDados(null);
    } finally {
      setCarregando(false);
    }
  }

  async function exportar(tipo: string, formato: string) {
    try {
      await baixarRelatorio(tipo, params({ formato }));
    } catch (err: any) {
      setErro(err.message);
    }
  }

  return (
    <>
      <h1>Pesquisa</h1>
      <form className="cartao" onSubmit={(e) => buscar(e, 1)}>
        <div className="grade">
          {me.admin && (
            <div><label htmlFor="uf">UF (admin)</label>
              <select id="uf" value={ufAdmin} onChange={(e) => setUfAdmin(e.target.value)}>
                {UFS.map((u) => <option key={u}>{u}</option>)}
              </select></div>
          )}
          <div><label htmlFor="ano">Ano</label>
            <select id="ano" value={f.ano} onChange={(e) => {
              const el = eleicoes.find((x) => String(x.ano) === e.target.value);
              setF({ ...f, ano: e.target.value, cd_eleicao: el ? String(el.cd_eleicao) : "" });
            }}>
              {anos.map((a) => <option key={a}>{a}</option>)}
            </select></div>
          <div><label htmlFor="el">Eleição</label>
            <select id="el" value={f.cd_eleicao} onChange={set("cd_eleicao")}>
              {eleicoesDoAno.map((e) => <option key={e.cd_eleicao} value={e.cd_eleicao}>{e.ds_eleicao}</option>)}
            </select></div>
          <div><label htmlFor="cargo">Cargo</label>
            <select id="cargo" value={f.cd_cargo} onChange={set("cd_cargo")}>
              <option value="">Todos</option>
              {cargos.map((c) => <option key={c.cd_cargo} value={c.cd_cargo}>{c.ds_cargo}</option>)}
            </select></div>
          <div><label htmlFor="turno">Turno</label>
            <select id="turno" value={f.turno} onChange={set("turno")}><option>1</option><option>2</option></select></div>
          <div><label htmlFor="mun">Município</label>
            <select id="mun" value={f.cd_municipio} onChange={set("cd_municipio")}>
              <option value="">Toda a UF</option>
              {municipios.map((m) => <option key={m.cd_municipio_tse} value={m.cd_municipio_tse}>{m.nome}</option>)}
            </select></div>
          {aba === "candidatos" && <>
            <div><label htmlFor="nome">Nome (urna ou completo)</label><input id="nome" value={f.nome} onChange={set("nome")} /></div>
            <div><label htmlFor="numero">Número</label><input id="numero" inputMode="numeric" value={f.numero} onChange={set("numero")} /></div>
          </>}
          {(aba === "candidatos" || aba === "ranking") &&
            <div><label htmlFor="partido">Partido (sigla)</label><input id="partido" value={f.partido} onChange={set("partido")} /></div>}
        </div>
        <div className="abas" role="tablist" style={{ marginTop: 12 }}>
          {(["candidatos", "ranking", "partidos", "totais"] as Aba[]).map((a) => (
            <button type="button" key={a} role="tab" aria-selected={aba === a} onClick={() => { setAba(a); setDados(null); }}>
              {a[0].toUpperCase() + a.slice(1)}
            </button>
          ))}
        </div>
        <div className="linha">
          <button type="submit" disabled={carregando || !f.ano}>{carregando ? "Buscando…" : "Buscar"}</button>
          {(aba === "ranking" || aba === "partidos") && ["csv", "xlsx", "pdf"].map((fm) => (
            <button type="button" className="secundario" key={fm} onClick={() => exportar(aba, fm)}>{fm.toUpperCase()}</button>
          ))}
        </div>
        {!eleicoes.length && <p className="pequeno">Nenhuma eleição importada ainda.</p>}
      </form>

      {erro && <p className="erro" role="alert">{erro}</p>}
      {dados && aba === "candidatos" && <TabelaCandidatos d={dados} pagina={page} ir={(p: number) => buscar(undefined, p)} escopo={escopo} />}
      {dados && aba === "ranking" && <TabelaRanking d={dados} pagina={page} ir={(p: number) => buscar(undefined, p)} ano={f.ano} escopo={escopo} />}
      {dados && aba === "partidos" && <TabelaPartidos d={dados} />}
      {dados && aba === "totais" && <Totais d={dados} />}
    </>
  );
}

function Paginacao({ total, pagina, ir, tamanho = 50 }: { total: number; pagina: number; ir: (p: number) => void; tamanho?: number }) {
  const paginas = Math.max(1, Math.ceil(total / tamanho));
  return (
    <div className="linha">
      <button className="secundario" disabled={pagina <= 1} onClick={() => ir(pagina - 1)}>Anterior</button>
      <span>Página {pagina} de {paginas} ({fmt(total)} registros)</span>
      <button className="secundario" disabled={pagina >= paginas} onClick={() => ir(pagina + 1)}>Próxima</button>
    </div>
  );
}

function linkCandidato(ano: any, sq: any, escopo: Record<string, string>) {
  const q = new URLSearchParams({ ano: String(ano), sq: String(sq), ...(escopo.uf ? { uf: escopo.uf } : {}) });
  return `/candidato?${q}`;
}

function TabelaCandidatos({ d, pagina, ir, escopo }: any) {
  const fotos = useFotos(d.itens[0]?.ano ?? null, d.itens.map((c: any) => c.sq_candidato), escopo.uf);
  return (
    <div className="cartao">
      <p className="pequeno">Votos do turno {d.turno} apurados na UF {d.escopo_uf}.</p>
      <div className="tabela-wrap"><table>
        <thead><tr><th>Nome de urna</th><th>Número</th><th>Partido</th><th>Cargo</th><th>Unidade</th><th className="num">Votos na UF</th><th>Situação</th></tr></thead>
        <tbody>{d.itens.map((c: any) => (
          <tr key={c.sq_candidato}>
            <td><Link className="com-foto" href={linkCandidato(c.ano, c.sq_candidato, escopo)}><Foto src={fotos[c.sq_candidato]} nome={c.nm_urna_candidato} />{c.nm_urna_candidato}</Link></td>
            <td>{c.nr_candidato}</td><td>{c.sg_partido}</td><td>{c.ds_cargo}</td><td>{c.nm_ue || c.sg_ue}</td>
            <td className="num">{fmt(c.votos)}</td><td>{c.situacao || "–"}</td>
          </tr>))}
        </tbody></table></div>
      {!d.itens.length && <p>Nenhum candidato encontrado.</p>}
      <Paginacao total={d.total} pagina={pagina} ir={ir} />
    </div>
  );
}

function TabelaRanking({ d, pagina, ir, ano, escopo }: any) {
  const fotos = useFotos(ano, d.itens.map((i: any) => i.sq_candidato), escopo.uf);
  const max = Math.max(1, ...d.itens.map((i: any) => Number(i.votos)));
  return (
    <div className="cartao">
      <p className="pequeno">Percentual sobre os votos nominais de todos os candidatos do cargo no escopo (UF {d.escopo.uf}{d.escopo.cd_municipio ? ", município selecionado" : ""}).</p>
      <div className="tabela-wrap"><table>
        <thead><tr><th>#</th><th>Candidato</th><th>Nº</th><th>Partido</th><th className="num">Votos</th><th className="num">%</th><th style={{ width: 160 }}></th><th>Situação</th></tr></thead>
        <tbody>{d.itens.map((i: any) => (
          <tr key={i.sq_candidato}>
            <td>{i.posicao}</td>
            <td><Link className="com-foto" href={linkCandidato(ano, i.sq_candidato, escopo)}><Foto src={fotos[i.sq_candidato]} nome={i.nm_urna_candidato} />{i.nm_urna_candidato}</Link></td>
            <td>{i.nr_candidato}</td><td>{i.sg_partido}</td><td className="num">{fmt(i.votos)}</td>
            <td className="num">{i.pct_votos_nominais ?? "–"}</td>
            <td><div className="barra" style={{ width: `${(100 * Number(i.votos)) / max}%` }} /></td>
            <td>{i.situacao || "–"}</td>
          </tr>))}
        </tbody></table></div>
      {!d.itens.length && <p>Sem resultados para estes filtros.</p>}
      <Paginacao total={d.total} pagina={pagina} ir={ir} />
    </div>
  );
}

function TabelaPartidos({ d }: any) {
  return (
    <div className="cartao">
      <p className="pequeno">{d.observacao}</p>
      <div className="tabela-wrap"><table>
        <thead><tr><th>Partido</th><th>Nº</th><th className="num">Candidatos</th><th className="num">Nominais</th><th className="num">Legenda</th><th className="num">Total</th></tr></thead>
        <tbody>{d.itens.map((p: any) => (
          <tr key={`${p.nr_partido}-${p.sg_partido}`}><td>{p.sg_partido}</td><td>{p.nr_partido}</td><td className="num">{fmt(p.candidatos)}</td>
            <td className="num">{fmt(p.votos_nominais)}</td><td className="num">{fmt(p.votos_legenda)}</td><td className="num">{fmt(p.votos_total)}</td></tr>))}
        </tbody></table></div>
      {!d.itens.length && <p>Sem resultados para estes filtros.</p>}
    </div>
  );
}

function Totais({ d }: any) {
  if (!d.disponivel) return <div className="cartao"><p>Totais de comparecimento ainda não importados para este recorte.</p></div>;
  const itens: [string, any][] = [["Aptos", d.aptos], ["Comparecimento", d.comparecimento], ["Abstenções", d.abstencoes],
    ["Votos válidos", d.votos_validos], ["Nominais", d.votos_nominais], ["Legenda", d.votos_legenda],
    ["Brancos", d.votos_brancos], ["Nulos", d.votos_nulos]];
  return (
    <div className="cartao">
      <div className="kpis">{itens.map(([k, v]) => <div className="kpi" key={k}><span className="pequeno">{k}</span><b>{fmt(v)}</b></div>)}</div>
      <p className="pequeno">{d.observacao}</p>
    </div>
  );
}
