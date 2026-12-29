"use client";

import { supabase } from "./supabase";

const API = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function token(): Promise<string> {
  const { data } = await supabase().auth.getSession();
  const t = data.session?.access_token;
  if (!t) throw new ApiError(401, "Faça login.");
  return t;
}

type Params = Record<string, string | number | boolean | null | undefined>;

function montarUrl(caminho: string, params?: Params): string {
  // API pode ser absoluta (https://api.exemplo.com) ou relativa ao site ("/api", servidor único).
  const base = typeof window !== "undefined" ? window.location.origin : "http://localhost";
  const u = new URL(API + caminho, base);
  for (const [k, v] of Object.entries(params || {})) {
    if (v !== undefined && v !== null && v !== "") u.searchParams.set(k, String(v));
  }
  return u.toString();
}

async function erro(r: Response): Promise<ApiError> {
  let msg = `Erro ${r.status}`;
  try {
    const corpo = await r.json();
    if (typeof corpo.detail === "string") msg = corpo.detail;
    else if (Array.isArray(corpo.detail)) msg = "Dados inválidos.";
  } catch {
    /* corpo não é JSON */
  }
  return new ApiError(r.status, msg);
}

export async function apiGet<T = any>(caminho: string, params?: Params): Promise<T> {
  const r = await fetch(montarUrl(caminho, params), {
    headers: { Authorization: `Bearer ${await token()}` },
    cache: "no-store",
  });
  if (!r.ok) throw await erro(r);
  return r.json();
}

export async function apiPost<T = any>(caminho: string, corpo: unknown): Promise<T> {
  const r = await fetch(montarUrl(caminho), {
    method: "POST",
    headers: { Authorization: `Bearer ${await token()}`, "Content-Type": "application/json" },
    body: JSON.stringify(corpo),
  });
  if (!r.ok) throw await erro(r);
  return r.json();
}

/** Baixa um relatório (CSV/XLSX/PDF) gerado pela API com a mesma autorização das telas. */
export async function baixarRelatorio(tipo: string, params: Params): Promise<void> {
  const r = await fetch(montarUrl(`/relatorios/${tipo}`, params), {
    headers: { Authorization: `Bearer ${await token()}` },
  });
  if (!r.ok) throw await erro(r);
  const blob = await r.blob();
  const disp = r.headers.get("Content-Disposition") || "";
  const nome = /filename="([^"]+)"/.exec(disp)?.[1] || `relatorio.${params.formato || "csv"}`;
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = nome;
  a.click();
  URL.revokeObjectURL(a.href);
}

export const fmt = (n: number | string | null | undefined) =>
  n === null || n === undefined ? "–" : Number(n).toLocaleString("pt-BR");
