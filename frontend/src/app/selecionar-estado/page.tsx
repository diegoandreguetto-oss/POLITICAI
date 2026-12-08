"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiGet, apiPost } from "@/lib/api";
import { supabase } from "@/lib/supabase";

type UF = { sigla: string; nome: string; regiao: string };

export default function SelecionarEstado() {
  const router = useRouter();
  const [ufs, setUfs] = useState<UF[]>([]);
  const [escolha, setEscolha] = useState<string | null>(null);
  const [confirmo, setConfirmo] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  useEffect(() => {
    (async () => {
      const { data } = await supabase().auth.getSession();
      if (!data.session) return router.replace("/login");
      const me = await apiGet("/me");
      if (me.uf || me.admin) return router.replace("/painel");
      setUfs(await apiGet<UF[]>("/ufs"));
    })().catch((e) => setErro(e.message));
  }, [router]);

  async function confirmar() {
    if (!escolha || !confirmo) return;
    setEnviando(true);
    setErro(null);
    try {
      await apiPost("/me/uf", { uf: escolha, confirmacao: true });
      router.replace("/painel");
    } catch (e: any) {
      setErro(e.message);
    } finally {
      setEnviando(false);
    }
  }

  const nome = ufs.find((u) => u.sigla === escolha)?.nome;
  return (
    <main className="conteudo">
      <div className="cartao">
        <h1>Escolha o seu estado</h1>
        <p className="aviso">
          <b>Atenção:</b> a UF escolhida fica gravada <b>definitivamente</b> na sua conta. Você só poderá
          consultar dados dessa UF e não poderá alterá-la depois.
        </p>
        <div className="ufs" role="group" aria-label="Unidades da Federação">
          {ufs.map((u) => (
            <button key={u.sigla} aria-pressed={escolha === u.sigla} onClick={() => { setEscolha(u.sigla); setConfirmo(false); }}>
              <b>{u.sigla}</b> — {u.nome}
            </button>
          ))}
        </div>
        {escolha && (
          <div className="cartao" style={{ marginTop: 16 }}>
            <label style={{ display: "flex", gap: 8, alignItems: "center", color: "inherit" }}>
              <input type="checkbox" style={{ width: "auto" }} checked={confirmo} onChange={(e) => setConfirmo(e.target.checked)} />
              Confirmo que minha UF é <b>{nome} ({escolha})</b> e entendo que não poderei alterá-la.
            </label>
            <div className="linha">
              <button onClick={confirmar} disabled={!confirmo || enviando}>Confirmar UF definitiva</button>
            </div>
          </div>
        )}
        {erro && <p className="erro" role="alert">{erro}</p>}
      </div>
    </main>
  );
}
