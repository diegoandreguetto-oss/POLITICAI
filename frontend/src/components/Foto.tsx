"use client";

import { useEffect, useState } from "react";
import { apiGet } from "@/lib/api";

/** Fotos oficiais do TSE para uma lista de candidatos do mesmo ano (uma única chamada à API). */
export function useFotos(ano: string | number | null, sqs: (string | number)[], uf?: string): Record<string, string> {
  const [fotos, setFotos] = useState<Record<string, string>>({});
  const chave = sqs.join(",");
  useEffect(() => {
    let ativo = true;
    setFotos({});
    if (ano && chave) {
      // Sem foto a tela continua útil: mostra as iniciais.
      apiGet<Record<string, string>>("/fotos", { ano, sqs: chave, uf }).then((f) => ativo && setFotos(f)).catch(() => {});
    }
    return () => { ativo = false; };
  }, [ano, chave, uf]);
  return fotos;
}

export function Foto({ src, nome, grande = false }: { src?: string; nome: string; grande?: boolean }) {
  const classe = grande ? "foto foto-grande" : "foto";
  if (src) {
    // eslint-disable-next-line @next/next/no-img-element
    return <img className={classe} src={src} alt={grande ? `Foto de ${nome}` : ""} />;
  }
  const iniciais = nome.split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]).join("");
  return <span className={`${classe} foto-vazia`} aria-hidden={!grande} title={grande ? "Foto não disponível" : undefined}>{iniciais}</span>;
}
