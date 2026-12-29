"use client";

import { FormEvent, useEffect, useState } from "react";
import { Protegido } from "@/components/Sessao";
import { apiGet, apiPost, fmt } from "@/lib/api";

const UFS = "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split(" ");

export default function Admin() {
  return (
    <Protegido exigirAdmin exigirUf={false}>
      <Conteudo />
    </Protegido>
  );
}

function Conteudo() {
  const [usuarios, setUsuarios] = useState<any[]>([]);
  const [auditoria, setAuditoria] = useState<any[]>([]);
  const [cargas, setCargas] = useState<any[]>([]);
  const [busca, setBusca] = useState("");
  const [alvo, setAlvo] = useState<any>(null);
  const [acao, setAcao] = useState<"uf" | "bloqueio">("uf");
  const [novaUf, setNovaUf] = useState("PR");
  const [just, setJust] = useState("");
  const [msg, setMsg] = useState<{ tipo: string; texto: string } | null>(null);

  async function carregar() {
    try {
      const [u, a, c] = await Promise.all([
        apiGet("/admin/usuarios", { busca }), apiGet("/admin/auditoria"), apiGet("/admin/cargas"),
      ]);
      setUsuarios(u); setAuditoria(a); setCargas(c);
    } catch (e: any) {
      setMsg({ tipo: "erro", texto: e.message });
    }
  }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { carregar(); }, []);

  async function executar(e: FormEvent) {
    e.preventDefault();
    if (!alvo) return;
    try {
      if (acao === "uf") await apiPost(`/admin/usuarios/${alvo.user_id}/uf`, { uf: novaUf, justificativa: just });
      else await apiPost(`/admin/usuarios/${alvo.user_id}/bloqueio`, { bloquear: !alvo.blocked, justificativa: just });
      setMsg({ tipo: "ok", texto: "Operação registrada na auditoria." });
      setAlvo(null); setJust("");
      carregar();
    } catch (err: any) {
      setMsg({ tipo: "erro", texto: err.message });
    }
  }

  return (
    <>
      <h1>Administração</h1>
      {msg && <p className={msg.tipo} role="status">{msg.texto}</p>}
      <div className="cartao">
        <h2>Usuários</h2>
        <form className="linha" onSubmit={(e) => { e.preventDefault(); carregar(); }}>
          <input placeholder="Buscar por e-mail" value={busca} onChange={(e) => setBusca(e.target.value)} style={{ maxWidth: 320 }} />
          <button type="submit">Buscar</button>
        </form>
        <div className="tabela-wrap"><table>
          <thead><tr><th>E-mail</th><th>UF</th><th>Admin</th><th>Bloqueado</th><th>Criado em</th><th></th></tr></thead>
          <tbody>{usuarios.map((u) => (
            <tr key={u.user_id}><td>{u.email}</td><td>{u.uf || "—"}</td><td>{u.is_admin ? "sim" : ""}</td><td>{u.blocked ? "sim" : ""}</td>
              <td>{new Date(u.created_at).toLocaleString("pt-BR")}</td>
              <td>{!u.is_admin && <button className="secundario" onClick={() => { setAlvo(u); setMsg(null); }}>Gerenciar</button>}</td></tr>))}
          </tbody></table></div>
      </div>

      {alvo && (
        <form className="cartao" onSubmit={executar}>
          <h2>Gerenciar {alvo.email}</h2>
          <div className="abas" role="tablist">
            <button type="button" role="tab" aria-selected={acao === "uf"} onClick={() => setAcao("uf")}>Troca excepcional de UF</button>
            <button type="button" role="tab" aria-selected={acao === "bloqueio"} onClick={() => setAcao("bloqueio")}>{alvo.blocked ? "Desbloquear" : "Bloquear"}</button>
          </div>
          {acao === "uf" && (
            <div style={{ maxWidth: 200 }}><label htmlFor="nuf">Nova UF (atual: {alvo.uf || "nenhuma"})</label>
              <select id="nuf" value={novaUf} onChange={(e) => setNovaUf(e.target.value)}>{UFS.map((u) => <option key={u}>{u}</option>)}</select></div>
          )}
          <label htmlFor="just" style={{ marginTop: 10 }}>Justificativa (obrigatória, mínimo 15 caracteres; ficará na auditoria permanente)</label>
          <textarea id="just" rows={3} minLength={15} required value={just} onChange={(e) => setJust(e.target.value)} />
          <div className="linha"><button type="submit">Confirmar</button><button type="button" className="secundario" onClick={() => setAlvo(null)}>Cancelar</button></div>
        </form>
      )}

      <div className="cartao">
        <h2>Auditoria de troca de UF</h2>
        <div className="tabela-wrap"><table>
          <thead><tr><th>Quando</th><th>Responsável</th><th>Usuário</th><th>Antes</th><th>Depois</th><th>Justificativa</th></tr></thead>
          <tbody>{auditoria.map((a) => (
            <tr key={a.id}><td>{new Date(a.created_at).toLocaleString("pt-BR")}</td><td>{a.admin_email}</td><td>{a.user_email}</td>
              <td>{a.uf_antes || "—"}</td><td>{a.uf_depois}</td><td style={{ whiteSpace: "normal" }}>{a.justificativa}</td></tr>))}
          </tbody></table></div>
        {!auditoria.length && <p className="pequeno">Nenhuma troca registrada.</p>}
      </div>

      <div className="cartao">
        <h2>Cargas de dados (TSE/IBGE)</h2>
        <div className="tabela-wrap"><table>
          <thead><tr><th>#</th><th>Conjunto</th><th>Ano</th><th>UF</th><th>Status</th><th className="num">Carregadas</th><th className="num">Quarentena</th><th>Reconciliado</th><th>Concluída</th><th>Erro</th></tr></thead>
          <tbody>{cargas.map((c) => (
            <tr key={c.id}><td>{c.id}</td><td>{c.conjunto}</td><td>{c.ano}</td><td>{c.uf}</td><td>{c.status}</td>
              <td className="num">{fmt(c.linhas_carregadas)}</td><td className="num">{fmt(c.linhas_quarentena)}</td>
              <td>{c.reconciliado === null ? "–" : c.reconciliado ? "sim" : "NÃO"}</td>
              <td>{c.concluida_em ? new Date(c.concluida_em).toLocaleString("pt-BR") : "–"}</td>
              <td style={{ whiteSpace: "normal", maxWidth: 300 }}>{c.erro || ""}</td></tr>))}
          </tbody></table></div>
        {!cargas.length && <p className="pequeno">Nenhuma carga executada ainda.</p>}
      </div>
    </>
  );
}
