-- POLITIC AI - 0400 funções de apoio às consultas e à administração.

-- Data da última carga concluída de um conjunto (informação pública, sem detalhes internos).
create function public.data_atualizacao(p_conjunto text, p_ano int default null)
returns table (conjunto text, ano smallint, ultima_carga timestamptz, url text)
language sql stable security definer set search_path = '' as $$
  select c.conjunto, c.ano, c.concluida_em, c.url
    from public.ingestao_cargas c
   where c.status = 'concluida' and c.conjunto = p_conjunto
     and (p_ano is null or c.ano = p_ano)
   order by c.concluida_em desc
   limit 1
$$;

-- Auditoria de troca de UF com e-mails (somente administradores).
create function public.admin_uf_audit(p_limit int default 200)
returns table (id bigint, created_at timestamptz, admin_id uuid, admin_email text,
               user_id uuid, user_email text, uf_antes char(2), uf_depois char(2), justificativa text)
language plpgsql stable security definer set search_path = '' as $$
begin
  if not private.is_admin() then
    raise exception 'Apenas administradores.' using errcode = '42501';
  end if;
  return query
    select a.id, a.created_at, a.admin_id, ua.email::text, a.user_id, uu.email::text,
           a.uf_before, a.uf_after, a.justificativa
      from public.uf_change_audit a
      left join auth.users ua on ua.id = a.admin_id
      left join auth.users uu on uu.id = a.user_id
     order by a.id desc
     limit least(greatest(p_limit, 1), 1000);
end;
$$;

revoke all on function public.data_atualizacao(text, int) from public, anon;
revoke all on function public.admin_uf_audit(int) from public, anon;
grant execute on function public.data_atualizacao(text, int) to authenticated;
grant execute on function public.admin_uf_audit(int) to authenticated;
