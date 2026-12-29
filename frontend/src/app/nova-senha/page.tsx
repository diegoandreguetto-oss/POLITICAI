"use client";

import { useRouter } from "next/navigation";
import { FormEvent, useState } from "react";
import { supabase } from "@/lib/supabase";

export default function NovaSenha() {
  const router = useRouter();
  const [senha, setSenha] = useState("");
  const [msg, setMsg] = useState<string | null>(null);

  async function salvar(e: FormEvent) {
    e.preventDefault();
    const { error } = await supabase().auth.updateUser({ password: senha });
    if (error) return setMsg(error.message);
    router.replace("/painel");
  }

  return (
    <main className="centro">
      <form className="cartao" onSubmit={salvar}>
        <h1>Nova senha</h1>
        <label htmlFor="senha">Nova senha (mínimo 8 caracteres)</label>
        <input id="senha" type="password" minLength={8} required autoComplete="new-password"
          value={senha} onChange={(e) => setSenha(e.target.value)} />
        <div className="linha"><button type="submit">Salvar</button></div>
        {msg && <p className="erro" role="alert">{msg}</p>}
      </form>
    </main>
  );
}
