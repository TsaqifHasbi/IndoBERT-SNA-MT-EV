"""
Multiplatform Social Network Analysis (SNA) & Buzzer Amplification Engine
=========================================================================
Tugas Akhir: Integrasi IndoBERT dan Multiplatform Social Network Analysis sebagai
Sistem Marketing Intelligence pada Riset Opini Publik Elektrifikasi Kendaraan
- Hybrid Edge Construction: Direct @Mentions + Coordinated Buzzer Amplification (is_repeated_content)
- Full Centrality Suite: In-Degree (KOL), Out-Degree (Initiator), Betweenness (Broker), PageRank, Modularity
"""

import os
import sys
import re
import json
import hashlib
import pandas as pd
import numpy as np
import networkx as nx
from collections import defaultdict, Counter

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA_DIR = os.path.join(PROJECT_ROOT, "data")
PARQUET_PATH = os.path.join(DATA_DIR, "enriched_corpus_for_sna.parquet")
CSV_PATH = os.path.join(DATA_DIR, "enriched_corpus_for_sna.csv")
MASTER_PARQUET = os.path.join(DATA_DIR, "master_scraped_corpus.parquet")
SNA_OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")
os.makedirs(SNA_OUTPUT_DIR, exist_ok=True)

SENTIMENT_COLORS = {
    "Positif": "#10B981",
    "Netral": "#64748B",
    "Negatif": "#EF4444",
}

MENTION_RE = re.compile(r"@([A-Za-z0-9_\.]{2,35})")


def clean_legacy_sna_outputs():
    """Hapus file .gexf/.json warisan proyek lama (MBG, KDMP, Sekolah_Rakyat) di sna/output/."""
    if not os.path.exists(SNA_OUTPUT_DIR):
        return
    legacy_prefixes = ("mbg", "kdmp", "sekolah_rakyat")
    for fn in os.listdir(SNA_OUTPUT_DIR):
        if fn.lower().startswith(legacy_prefixes):
            try:
                os.remove(os.path.join(SNA_OUTPUT_DIR, fn))
                print(f"   🧹 Menghapus file graf warisan lama: {fn}")
            except Exception:
                pass


def build_sna_by_sentiment(df_source=None, topic_filter=None, min_interactions=1):
    label_topic = topic_filter if topic_filter and topic_filter.lower() != "all" else "All_Topics"
    print("\n" + "=" * 78)
    print(f"🌐 MEMBANGUN GRAF MULTIPLATFORM SNA & DETEKSI BUZZER — TOPIK: {label_topic}")
    print("=" * 78)

    if df_source is not None:
        df = df_source
    elif os.path.exists(PARQUET_PATH):
        df = pd.read_parquet(PARQUET_PATH)
    elif os.path.exists(CSV_PATH):
        df = pd.read_csv(CSV_PATH, low_memory=False)
    elif os.path.exists(MASTER_PARQUET):
        df = pd.read_parquet(MASTER_PARQUET)
    else:
        print(f"[!] Dataset belum tersedia di {DATA_DIR}.")
        return None

    if topic_filter and topic_filter.lower() not in ("all", "all_topics", "semua"):
        df = df[df["topic"].astype(str).str.lower() == topic_filter.lower()].copy()

    if df.empty:
        print(f"   [SKIP] Tidak ada baris data untuk topik '{label_topic}'.")
        return None

    print(f"📊 Total baris korpus diproses: {len(df):,}")

    G = nx.DiGraph()
    author_sentiments = defaultdict(lambda: {"Positif": 0, "Netral": 0, "Negatif": 0})
    author_emotions = defaultdict(lambda: defaultdict(int))
    author_platforms = defaultdict(set)
    author_engagements = defaultdict(int)
    author_buzzer_posts = defaultdict(int)

    target_sentiments = defaultdict(lambda: {"Positif": 0, "Netral": 0, "Negatif": 0})
    target_emotions = defaultdict(lambda: defaultdict(int))
    edges_dict = defaultdict(lambda: {"weight": 0, "sentiments": Counter(), "emotions": Counter(), "types": set()})

    # Grouping narasi identik untuk mendeteksi jaringan amplifikasi terkoordinasi / Buzzer
    narrative_buckets = defaultdict(list)

    authors_col = df["author"].fillna("").astype(str).tolist()
    texts_col = df["cleaned_content"].fillna("").astype(str).tolist()
    raw_col = (df["raw_content"] if "raw_content" in df.columns else df["cleaned_content"]).fillna("").astype(str).tolist()
    sents_col = (df["sentiment_name"] if "sentiment_name" in df.columns else df.get("predicted_sentiment", pd.Series(["Netral"] * len(df)))).fillna("Netral").astype(str).tolist()
    emos_col = (df["emotion"] if "emotion" in df.columns else pd.Series(["Neutral"] * len(df))).fillna("Neutral").astype(str).tolist()
    plats_col = df["platform"].fillna("Web").astype(str).tolist()
    engs_col = pd.to_numeric(df.get("total_engagement", 0), errors="coerce").fillna(0).astype(int).tolist()
    rep_col = df["is_repeated_content"].fillna(False).astype(bool).tolist() if "is_repeated_content" in df.columns else [False] * len(df)

    for src_raw, clean_t, raw_t, sent, emo, plat, eng, is_rep in zip(
        authors_col, texts_col, raw_col, sents_col, emos_col, plats_col, engs_col, rep_col
    ):
        source_user = src_raw.strip().lstrip("@").lower()
        if not source_user or source_user in ("nan", "none", "anonim", ""):
            continue

        author_sentiments[source_user][sent] = author_sentiments[source_user].get(sent, 0) + 1
        author_emotions[source_user][emo] += 1
        author_platforms[source_user].add(plat)
        author_engagements[source_user] += int(eng)
        if is_rep:
            author_buzzer_posts[source_user] += 1

        # 1. Interaksi Langsung (@mention) pada teks asli maupun bersih
        mentions = MENTION_RE.findall(raw_t) or MENTION_RE.findall(clean_t)
        for m in mentions:
            tgt = m.strip().lstrip("@").lower()
            if tgt and tgt != source_user and len(tgt) >= 2:
                target_sentiments[tgt][sent] = target_sentiments[tgt].get(sent, 0) + 1
                target_emotions[tgt][emo] += 1
                ek = (source_user, tgt)
                edges_dict[ek]["weight"] += 1
                edges_dict[ek]["sentiments"][sent] += 1
                edges_dict[ek]["emotions"][emo] += 1
                edges_dict[ek]["types"].add("mention")

        # 2. Lacak narasi identik lintas akun (Coordinated Buzzer / Media Syndication)
        norm_txt = re.sub(r"\s+", " ", clean_t.lower()).strip()
        if len(norm_txt) >= 35:
            h_key = hashlib.md5(norm_txt.encode("utf-8", errors="ignore")).hexdigest()
            narrative_buckets[h_key].append((source_user, int(eng), sent, emo, plat))

    # Tambahkan relasi ko-amplifikasi (akun penyebar -> akun hub engagement tertinggi pada narasi identik)
    buzzer_edges_added = 0
    for entries in narrative_buckets.values():
        distinct_users = {u for u, _, _, _, _ in entries}
        if len(distinct_users) >= 2:
            # Pilih hub utama (engagement terbesar) sebagai rujukan narasi
            hub_user, _, hub_sent, hub_emo, _ = max(entries, key=lambda x: x[1])
            for amp_user, _, s_val, e_val, _ in entries:
                if amp_user != hub_user:
                    author_buzzer_posts[amp_user] += 1
                    ek = (amp_user, hub_user)
                    edges_dict[ek]["weight"] += 1
                    edges_dict[ek]["sentiments"][s_val] += 1
                    edges_dict[ek]["emotions"][e_val] += 1
                    edges_dict[ek]["types"].add("co_amplification")
                    buzzer_edges_added += 1

    all_users = set(author_sentiments.keys()) | set(target_sentiments.keys())
    for user in all_users:
        s_counts = author_sentiments[user] if sum(author_sentiments[user].values()) > 0 else target_sentiments[user]
        dom_sent = max(s_counts, key=s_counts.get) if s_counts else "Netral"
        e_counts = author_emotions[user] if sum(author_emotions[user].values()) > 0 else target_emotions[user]
        dom_emo = max(e_counts, key=e_counts.get) if e_counts else "Neutral"

        pos_cnt = s_counts.get("Positif", 0)
        neg_cnt = s_counts.get("Negatif", 0)
        tot_cnt = sum(s_counts.values())
        actor_nss = round(((pos_cnt - neg_cnt) / tot_cnt * 100), 2) if tot_cnt > 0 else 0.0
        plats = sorted(author_platforms.get(user, set()))
        plat_str = "Lintas-Platform" if len(plats) > 1 else (plats[0] if plats else "Mentioned")

        G.add_node(
            user,
            platform=plat_str,
            sentiment=dom_sent,
            emotion=dom_emo,
            nss=float(actor_nss),
            total_engagement=int(author_engagements.get(user, 0)),
            is_buzzer_suspect=bool(author_buzzer_posts.get(user, 0) >= 2),
            color=SENTIMENT_COLORS.get(dom_sent, "#64748B"),
        )

    for (src, tgt), data in edges_dict.items():
        if data["weight"] >= min_interactions:
            most_sent = data["sentiments"].most_common(1)[0][0]
            most_emo = data["emotions"].most_common(1)[0][0]
            e_type = "+".join(sorted(data["types"]))
            G.add_edge(src, tgt, weight=int(data["weight"]), sentiment=most_sent, emotion=most_emo, interaction_type=e_type)

    # Filter isolated nodes jika graf besar agar Gephi & metrik fokus pada aktor berinteraksi
    if G.number_of_edges() > 0:
        connected_nodes = [n for n, d in G.degree() if d > 0]
        G_active = G.subgraph(connected_nodes).copy()
    else:
        G_active = G

    print(f"   • Total Aktor Terhubung : {G_active.number_of_nodes():,} nodes")
    print(f"   • Total Relasi Interaksi: {G_active.number_of_edges():,} edges (Termasuk {buzzer_edges_added:,} relasi ko-amplifikasi/buzzer)")

    in_degrees = dict(G_active.in_degree(weight="weight"))
    out_degrees = dict(G_active.out_degree(weight="weight"))
    nx.set_node_attributes(G_active, in_degrees, "in_degree")
    nx.set_node_attributes(G_active, out_degrees, "out_degree")

    # Betweenness Centrality (exact untuk <=500 node, k=200 aproksimasi cepat untuk graf raksasa)
    n_act = G_active.number_of_nodes()
    if n_act > 0:
        k_sample = None if n_act <= 500 else min(200, n_act)
        betweenness = nx.betweenness_centrality(G_active, k=k_sample, weight="weight", seed=42)
        try:
            pagerank = nx.pagerank(G_active, weight="weight", max_iter=100)
        except Exception:
            pagerank = {n: 0.0 for n in G_active.nodes()}
    else:
        betweenness = {}
        pagerank = {}

    nx.set_node_attributes(G_active, {k: round(float(v), 6) for k, v in betweenness.items()}, "betweenness")
    nx.set_node_attributes(G_active, {k: round(float(v), 6) for k, v in pagerank.items()}, "pagerank")

    # Deteksi Komunitas (Modularity)
    modularity_score = 0.0
    num_communities = 0
    if G_active.number_of_edges() > 0:
        try:
            undir = G_active.to_undirected()
            comms = list(nx.community.greedy_modularity_communities(undir, weight="weight"))
            num_communities = len(comms)
            modularity_score = round(float(nx.community.modularity(undir, comms, weight="weight")), 4)
            comm_map = {}
            for cid, cset in enumerate(comms):
                for node in cset:
                    comm_map[node] = int(cid)
            nx.set_node_attributes(G_active, comm_map, "community_id")
        except Exception:
            pass

    top_influencers = sorted(in_degrees.items(), key=lambda x: x[1], reverse=True)[:20]
    top_nodes_data = []
    for i, (u, score) in enumerate(top_influencers, 1):
        nd = G_active.nodes[u]
        top_nodes_data.append({
            "rank": i,
            "user": u,
            "in_degree": int(score),
            "out_degree": int(out_degrees.get(u, 0)),
            "betweenness": round(float(betweenness.get(u, 0.0)), 5),
            "pagerank": round(float(pagerank.get(u, 0.0)), 6),
            "sentiment": nd["sentiment"],
            "emotion": nd["emotion"],
            "nss": nd["nss"],
            "platform": nd["platform"],
            "is_buzzer_suspect": bool(nd.get("is_buzzer_suspect", False)),
            "engagement": int(nd["total_engagement"]),
        })

    prefix = f"{label_topic.lower()}_"
    gexf_path = os.path.join(SNA_OUTPUT_DIR, f"{prefix}sna_by_sentiment.gexf")
    nx.write_gexf(G_active, gexf_path)

    json_path = os.path.join(SNA_OUTPUT_DIR, f"{prefix}sna_summary.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "topic": label_topic,
                "total_nodes": G_active.number_of_nodes(),
                "total_edges": G_active.number_of_edges(),
                "buzzer_co_amplification_edges": buzzer_edges_added,
                "num_communities": num_communities,
                "modularity": modularity_score,
                "top_influencers": top_nodes_data,
            },
            f,
            indent=2,
            ensure_ascii=False,
        )
    print(f"   ✅ Modularity: {modularity_score:.4f} ({num_communities} komunitas) | Disimpan: {os.path.basename(gexf_path)}")
    return G_active


def build_all_ev_sna():
    clean_legacy_sna_outputs()
    src_df = None
    if os.path.exists(PARQUET_PATH):
        src_df = pd.read_parquet(PARQUET_PATH)
    elif os.path.exists(MASTER_PARQUET):
        src_df = pd.read_parquet(MASTER_PARQUET)

    for top in ["All_Topics", "Elektrifikasi_Kendaraan", "Mobil_Listrik", "Motor_Listrik"]:
        build_sna_by_sentiment(df_source=src_df, topic_filter=top)


if __name__ == "__main__":
    build_all_ev_sna()
