"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { createContext, ReactNode, useContext, useEffect, useState } from "react";
import { apiGet } from "@/lib/api";
import { supabase } from "@/lib/supabase";

export type Me = { user_id: string; email: string | null; uf: string | null; bloqueado: boolean; admin: boolean };

const Ctx = createContext<Me | null>(null);
export const useMe = () => useContext(Ctx) as Me;

/**
 * Protege uma página: exige login; se o usuário ainda não escolheu a UF, envia para a
 * escolha (exceto administradores). A autorização real é feita na API e no banco (RLS);
 * isto é só a navegação.
 */
export function Protegido({ children, exigirUf = true, exigirAdmin = false }:
  { children: ReactNode; exigirUf?: boolean; exigirAdmin?: boolean }) {
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [erro, setErro] = useState<string | null>(null);

  useEffect(() => {
    let ativo = true;
    (async () => {
      try {
        const { data } = await supabase().auth.getSession();
        if (!data.session) return router.replace("/login");
        const dados = await apiGet<Me>("/me");
        if (!ativo) return;
        if (dados.bloqueado) return setErro("Seu acesso está bloqueado. Procure o administrador.");
        if (exigirAdmin && !dados.admin) return setErro("Área restrita a administradores.");
        if (exigirUf && !dados.uf && !dados.admin) return router.replace("/selecionar-estado");
        setMe(dados);
      } catch (e: any) {
        if (e?.status === 401) return router.replace("/login");
        setErro(e?.message || "Não foi possível carregar sua sessão.");
      }
    })();
    return () => {
      ativo = false;
    };
  }, [router, exigirUf, exigirAdmin]);

  if (erro) return <main className="conteudo"><p className="erro" role="alert">{erro}</p></main>;
  if (!me) return <main className="conteudo"><p aria-busy="true">Carregando…</p></main>;
  return (
    <Ctx.Provider value={me}>
      <Cabecalho me={me} />
      <main className="conteudo">{children}</main>
    </Ctx.Provider>
  );
}

function Cabecalho({ me }: { me: Me }) {
  const router = useRouter();
  async function sair() {
    await supabase().auth.signOut();
    router.replace("/login");
  }
  return (
    <header className="topo">
      <Link href="/painel" className="marca">POLITIC AI</Link>
      <nav aria-label="Principal">
        <Link href="/pesquisa">Pesquisa</Link>
        {me.admin && <Link href="/admin">Administração</Link>}
      </nav>
      <div className="usuario">
        {me.uf ? <span className="selo" title="UF definitiva da sua conta">UF: {me.uf}</span> : <span className="selo">Administrador</span>}
        <span className="email">{me.email}</span>
        <button className="secundario" onClick={sair}>Sair</button>
      </div>
    </header>
  );
}
