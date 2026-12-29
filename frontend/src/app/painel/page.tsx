"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Protegido, useMe } from "@/components/Sessao";
import { apiGet } from "@/lib/api";

export default function Painel() {
  return (
    <Protegido>
      <Conteudo />
    </Protegido>
  );
}

function Conteudo() {
  const me = useMe();
  const [eleicoes, setEleicoes] = useState<any[] | null>(null);
  const [erro, setErro] = useState<string | null>(null);

  useEffect(() => {
    const params = me.admin ? { uf: me.uf || "DF" } : undefined;
    apiGet<any[]>("/eleicoes", params).then(setEleicoes).catch((e) => setErro(e.message));
  }, [me]);

  return (
    <>
      <h1>Painel</h1>
      <div className="cartao">
        {me.uf && !me.admin ? (
          <p>Sua UF definitiva é <b>{me.uf}</b>. Todas as consultas, rankings e relatórios mostram apenas dados desta UF.</p>
        ) : (
          <p>Você é administrador: escolha a UF em cada consulta.</p>
        )}
        <div className="linha">
          <Link href="/pesquisa"><button>Pesquisar candidatos e resultados</button></Link>
          {me.admin && <Link href="/admin"><button className="secundario">Administração</button></Link>}
        </div>
      </div>
      <div className="cartao">
        <h2>Eleições disponíveis na base</h2>
        {erro && <p className="erro">{erro}</p>}
        {eleicoes === null ? <p>Carregando…</p> : eleicoes.length === 0 ? (
          <p className="pequeno">Nenhuma eleição importada ainda. O administrador precisa executar a ingestão do TSE.</p>
        ) : (
          <ul>{eleicoes.map((e) => <li key={`${e.ano}-${e.cd_eleicao}`}>{e.ano} — {e.ds_eleicao}</li>)}</ul>
        )}
      </div>
    </>
  );
}
