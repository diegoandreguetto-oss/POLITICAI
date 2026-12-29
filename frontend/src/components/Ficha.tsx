"use client";

import { fmt } from "@/lib/api";

const reais = (v: any) => (v === null || v === undefined ? "–" : Number(v).toLocaleString("pt-BR", { style: "currency", currency: "BRL" }));
const data = (v: string | null) => (v ? v.split("-").reverse().join("/") : null);
const simNao = (v: string | null) => (v === "S" ? "Sim" : v === "N" ? "Não" : null);

/** Informações declaradas pelo candidato: cadastro, chapa, bens e prestação de contas. */
export function Ficha({ d }: { d: any }) {
  const c = d.cadastro;
  if (!c) return <div className="cartao"><h2>Informações do candidato</h2><p>O cadastro desta eleição ainda não foi importado.</p></div>;
  const campos: [string, any][] = [
    ["Nome completo", c.nm_candidato], ["Nome social", c.nm_social_candidato],
    ["Nascimento", [data(c.dt_nascimento), c.sg_uf_nascimento].filter(Boolean).join(" · ")],
    ["Idade na posse", c.nr_idade_data_posse ? `${c.nr_idade_data_posse} anos` : null],
    ["Gênero", c.ds_genero], ["Cor/raça", c.ds_cor_raca], ["Estado civil", c.ds_estado_civil],
    ["Escolaridade", c.ds_grau_instrucao], ["Ocupação", c.ds_ocupacao],
    ["Partido", [c.sg_partido, c.nm_partido].filter(Boolean).join(" · ")],
    ["Coligação ou federação", c.nm_coligacao || c.sg_federacao], ["Composição", c.ds_composicao_coligacao],
    ["Situação da candidatura", c.ds_detalhe_situacao_cand || c.ds_situacao_candidatura], ["Resultado", c.ds_sit_tot_turno],
    ["Concorre à reeleição", simNao(c.st_reeleicao)],
    ["Limite de gastos", Number(c.vr_despesa_max_campanha) > 0 ? reais(c.vr_despesa_max_campanha) : null],
    ...d.chapa.map((v: any) => [v.ds_cargo, `${v.nm_urna_candidato} (${v.sg_partido})`] as [string, any]),
  ];
  return (
    <div className="cartao">
      <h2>Informações do candidato</h2>
      <dl className="ficha">
        {campos.filter(([, v]) => v).map(([k, v], i) => <div key={`${k}${i}`}><dt>{k}</dt><dd>{v}</dd></div>)}
      </dl>
      <details>
        <summary>Bens declarados: {d.bens.length ? `${reais(d.bens_total)} em ${fmt(d.bens.length)} ${d.bens.length === 1 ? "item" : "itens"}` : "nenhum na base"}</summary>
        {d.bens.length > 0 && <div className="tabela-wrap"><table className="quebra">
          <thead><tr><th>Tipo</th><th>Descrição</th><th className="num">Valor</th></tr></thead>
          <tbody>{d.bens.map((b: any, i: number) => <tr key={i}><td>{b.ds_tipo_bem || "–"}</td><td>{b.ds_bem || "–"}</td><td className="num">{reais(b.vr_bem)}</td></tr>)}</tbody>
        </table></div>}
      </details>
      <Contas titulo="Receitas de campanha" itens={d.contas.receitas} total={d.receitas_total} />
      <Contas titulo="Despesas de campanha" itens={d.contas.despesas} total={d.despesas_total} />
      <p className="pequeno">{d.observacao}</p>
    </div>
  );
}

function Contas({ titulo, itens, total }: { titulo: string; itens: any[]; total: any }) {
  return (
    <details>
      <summary>{titulo}: {itens.length ? reais(total) : "nenhuma na base"}</summary>
      {itens.length > 0 && <div className="tabela-wrap"><table className="quebra">
        <thead><tr><th>Origem</th><th className="num">Lançamentos</th><th className="num">Valor</th></tr></thead>
        <tbody>{itens.map((r) => <tr key={r.origem}><td>{r.origem}</td><td className="num">{fmt(r.lancamentos)}</td><td className="num">{reais(r.valor)}</td></tr>)}</tbody>
      </table></div>}
    </details>
  );
}
