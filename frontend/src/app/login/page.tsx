"use client";

import { useRouter } from "next/navigation";
import { FormEvent, useState } from "react";
import { supabase } from "@/lib/supabase";

type Modo = "entrar" | "cadastrar" | "recuperar";

export default function Login() {
  const router = useRouter();
  const [modo, setModo] = useState<Modo>("entrar");
  const [email, setEmail] = useState("");
  const [senha, setSenha] = useState("");
  const [msg, setMsg] = useState<{ tipo: "erro" | "ok"; texto: string } | null>(null);
  const [enviando, setEnviando] = useState(false);

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setMsg(null);
    setEnviando(true);
    try {
      const auth = supabase().auth;
      if (modo === "entrar") {
        const { error } = await auth.signInWithPassword({ email, password: senha });
        if (error) throw error;
        router.replace("/painel");
      } else if (modo === "cadastrar") {
        const { error } = await auth.signUp({
          email, password: senha, options: { emailRedirectTo: `${window.location.origin}/painel` },
        });
        if (error) throw error;
        setMsg({ tipo: "ok", texto: "Conta criada. Confirme pelo link enviado ao seu e-mail e depois entre." });
      } else {
        const { error } = await auth.resetPasswordForEmail(email, { redirectTo: `${window.location.origin}/nova-senha` });
        if (error) throw error;
        setMsg({ tipo: "ok", texto: "Se o e-mail existir, você receberá um link para criar nova senha." });
      }
    } catch (err: any) {
      setMsg({ tipo: "erro", texto: traduzir(err?.message) });
    } finally {
      setEnviando(false);
    }
  }

  return (
    <main className="centro">
      <div className="cartao">
        <h1>POLITIC AI</h1>
        <p className="pequeno">Inteligência eleitoral com dados oficiais do TSE.</p>
        <div className="abas" role="tablist">
          {(["entrar", "cadastrar", "recuperar"] as Modo[]).map((m) => (
            <button key={m} role="tab" aria-selected={modo === m} onClick={() => { setModo(m); setMsg(null); }}>
              {m === "entrar" ? "Entrar" : m === "cadastrar" ? "Criar conta" : "Esqueci a senha"}
            </button>
          ))}
        </div>
        <form onSubmit={enviar}>
          <label htmlFor="email">E-mail</label>
          <input id="email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          {modo !== "recuperar" && (
            <>
              <label htmlFor="senha" style={{ marginTop: 10 }}>Senha</label>
              <input id="senha" type="password" minLength={8} required value={senha}
                autoComplete={modo === "entrar" ? "current-password" : "new-password"}
                onChange={(e) => setSenha(e.target.value)} />
            </>
          )}
          <div className="linha">
            <button type="submit" disabled={enviando}>
              {modo === "entrar" ? "Entrar" : modo === "cadastrar" ? "Criar conta" : "Enviar link"}
            </button>
          </div>
        </form>
        {msg && <p className={msg.tipo} role="status">{msg.texto}</p>}
      </div>
    </main>
  );
}

function traduzir(m?: string): string {
  if (!m) return "Não foi possível concluir.";
  if (/invalid login credentials/i.test(m)) return "E-mail ou senha incorretos.";
  if (/email not confirmed/i.test(m)) return "Confirme seu e-mail pelo link recebido antes de entrar.";
  if (/already registered/i.test(m)) return "Este e-mail já tem conta. Use Entrar.";
  if (/password/i.test(m)) return "Senha não aceita: use pelo menos 8 caracteres.";
  return m;
}
