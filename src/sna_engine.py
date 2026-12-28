import os
import re
import hashlib
import networkx as nx
import pandas as pd
# pyrefly: ignore[missing-import]
import numpy as np
# pyrefly: ignore[missing-import]
from pyvis.network import Network

SENTIMENT_COLORS = {
    'Positif': '#10B981',  # Emerald Green
    'Netral': '#64748B',   # Slate Grey
    'Negatif': '#EF4444',  # Crimson Red
}

EMOTION_COLORS = {
    'Joy': '#10B981', 'Senang': '#10B981',
    'Percaya': '#06B6D4', 'Trust': '#06B6D4',
    'Antisipasi': '#F59E0B', 'Anticipation': '#F59E0B',
    'Marah': '#EF4444', 'Anger': '#EF4444',
    'Takut': '#8B5CF6', 'Fear': '#8B5CF6',
    'Jijik': '#84CC16', 'Disgust': '#84CC16',
    'Sedih': '#3B82F6', 'Sadness': '#3B82F6',
    'Surprise': '#A78BFA', 'Terkejut': '#A78BFA',
    'Informatif': '#64748B', 'Netral': '#64748B', 'Neutral': '#64748B',
}

MENTION_RE = re.compile(r'@([A-Za-z0-9_.]{2,35})')


def extract_mentions(text):
    if not isinstance(text, str):
        return []
    return MENTION_RE.findall(text)


def build_sna_network(df, max_nodes=100, topic_filter=None, platform_filter=None, mode='sentiment'):
    """
    Membangun graf Multiplatform SNA interaktif berbobot secara cepat (tanpa iterrows):
    - Menggabungkan relasi @mention langsung + ko-amplifikasi narasi identik (deteksi Buzzer/Sindikasi)
    - Filter: Elektrifikasi_Kendaraan, Mobil_Listrik, Motor_Listrik, atau Semua
    """
    sub_df = df
    if topic_filter and topic_filter not in ('Semua', 'Semua Topik', 'All_Topics'):
        sub_df = sub_df[sub_df['topic'] == topic_filter]

    if platform_filter and platform_filter not in ('Semua', 'Semua Platform'):
        sub_df = sub_df[sub_df['platform'] == platform_filter]

    G = nx.DiGraph()
    if len(sub_df) == 0:
        return G

    author_sentiments = {}
    author_emotions = {}
    author_platforms = {}
    author_buzzer_cnt = {}
    target_sentiments = {}
    target_emotions = {}
    narrative_groups = {}

    authors = sub_df['author'].fillna('').astype(str).tolist()
    clean_texts = sub_df['cleaned_content'].fillna('').astype(str).tolist()
    raw_texts = (sub_df['raw_content'] if 'raw_content' in sub_df.columns else sub_df['cleaned_content']).fillna('').astype(str).tolist()
    sents = (sub_df['sentiment_name'] if 'sentiment_name' in sub_df.columns else pd.Series(['Netral'] * len(sub_df))).fillna('Netral').astype(str).tolist()
    emos = (sub_df['emotion'] if 'emotion' in sub_df.columns else pd.Series(['Neutral'] * len(sub_df))).fillna('Neutral').astype(str).tolist()
    plats = sub_df['platform'].fillna('Other').astype(str).tolist()
    engs = pd.to_numeric(sub_df.get('total_engagement', 0), errors='coerce').fillna(0).astype(int).tolist()

    for auth_raw, c_txt, r_txt, sent, emo, plat, eng in zip(authors, clean_texts, raw_texts, sents, emos, plats, engs):
        author = auth_raw.strip().lstrip('@').lower()
        if not author or author in ('nan', 'anonim', 'none', ''):
            continue

        if author not in author_sentiments:
            author_sentiments[author] = {'Positif': 0, 'Netral': 0, 'Negatif': 0}
        author_sentiments[author][sent] = author_sentiments[author].get(sent, 0) + 1

        if author not in author_emotions:
            author_emotions[author] = {}
        author_emotions[author][emo] = author_emotions[author].get(emo, 0) + 1
        author_platforms[author] = plat

        mentions = extract_mentions(r_txt) or extract_mentions(c_txt)
        for m in mentions:
            target = m.strip().lstrip('@').lower()
            if target and target != author:
                if target not in target_sentiments:
                    target_sentiments[target] = {'Positif': 0, 'Netral': 0, 'Negatif': 0}
                target_sentiments[target][sent] = target_sentiments[target].get(sent, 0) + 1
                if target not in target_emotions:
                    target_emotions[target] = {}
                target_emotions[target][emo] = target_emotions[target].get(emo, 0) + 1

                if G.has_edge(author, target):
                    G[author][target]['weight'] += 1
                else:
                    G.add_edge(author, target, weight=1, sentiment=sent, emotion=emo, platform=plat, edge_type='mention')

        # Ko-amplifikasi narasi identik (deteksi Buzzer / kampanye lintas akun & portal)
        norm_t = re.sub(r'\s+', ' ', c_txt.lower()).strip()
        if len(norm_t) >= 35:
            hk = hashlib.md5(norm_t.encode('utf-8', errors='ignore')).hexdigest()
            narrative_groups.setdefault(hk, []).append((author, eng, sent, emo, plat))

    for items in narrative_groups.values():
        uniq_a = {a for a, _, _, _, _ in items}
        if len(uniq_a) >= 2:
            hub_a, _, _, _, _ = max(items, key=lambda x: x[1])
            for amp_a, _, s_v, e_v, p_v in items:
                if amp_a != hub_a:
                    author_buzzer_cnt[amp_a] = author_buzzer_cnt.get(amp_a, 0) + 1
                    if G.has_edge(amp_a, hub_a):
                        G[amp_a][hub_a]['weight'] += 1
                    else:
                        G.add_edge(amp_a, hub_a, weight=1, sentiment=s_v, emotion=e_v, platform=p_v, edge_type='co_amplification')

    # Fallback ko-tagar / top-author jika subset platform sangat kecil (<10 node terhubung)
    if len(G.nodes()) < 10 and len(sub_df) > 0:
        top_authors = sub_df['author'].value_counts().head(min(max_nodes, 25)).index.tolist()
        for i in range(len(top_authors) - 1):
            a1 = str(top_authors[i]).strip().lstrip('@').lower()
            a2 = str(top_authors[i + 1]).strip().lstrip('@').lower()
            if a1 and a2 and a1 != a2 and a1 != 'anonim' and a2 != 'anonim':
                G.add_edge(a1, a2, weight=1, sentiment='Netral', emotion='Neutral', edge_type='co_topic')

    if len(G.nodes()) > max_nodes:
        top_nodes = sorted(
            G.nodes(),
            key=lambda n: G.in_degree(n, weight='weight') * 2 + G.out_degree(n, weight='weight'),
            reverse=True
        )[:max_nodes]
        G = G.subgraph(top_nodes).copy()

    try:
        betweenness = nx.betweenness_centrality(G, weight='weight')
    except Exception:
        betweenness = {n: 0.0 for n in G.nodes()}

    for node in list(G.nodes()):
        s_counts = author_sentiments.get(node)
        if not s_counts or sum(s_counts.values()) == 0:
            s_counts = target_sentiments.get(node, {'Positif': 0, 'Netral': 1, 'Negatif': 0})
        dom_sent = max(s_counts, key=s_counts.get) if s_counts else 'Netral'

        e_counts = author_emotions.get(node)
        if not e_counts or sum(e_counts.values()) == 0:
            e_counts = target_emotions.get(node, {'Neutral': 1})
        dom_emo = max(e_counts, key=e_counts.get) if e_counts else 'Neutral'

        in_deg = G.in_degree(node, weight='weight')
        out_deg = G.out_degree(node, weight='weight')
        bw = round(betweenness.get(node, 0.0), 4)
        bz_flag = "Ya (Amplifikasi Seragam)" if author_buzzer_cnt.get(node, 0) >= 2 else "Organik"

        if mode == 'emotion':
            color = EMOTION_COLORS.get(dom_emo, '#64748B')
            badge = f"Emosi: <b>{dom_emo}</b>"
        else:
            color = SENTIMENT_COLORS.get(dom_sent, '#64748B')
            badge = f"Sentimen: <b>{dom_sent}</b>"

        size = min(max(12, 12 + in_deg * 2.5), 50)
        clean_node = f"@{str(node).strip().lstrip('@')}"
        tooltip = (
            f"<div style='font-family:Inter,sans-serif; padding:6px;'>"
            f"<b style='color:#38BDF8; font-size:14px;'>{clean_node}</b><br>"
            f"{badge}<br>"
            f"In-Degree (Dirujuk): <b>{in_deg}</b><br>"
            f"Out-Degree (Menyebut): <b>{out_deg}</b><br>"
            f"Betweenness Centrality: <b>{bw}</b><br>"
            f"Pola Akun: <b>{bz_flag}</b><br>"
            f"Platform: {author_platforms.get(node, 'Lintas-Platform')}"
            f"</div>"
        )

        G.nodes[node]['sentiment'] = dom_sent
        G.nodes[node]['emotion'] = dom_emo
        G.nodes[node]['color'] = color
        G.nodes[node]['in_degree'] = int(in_deg)
        G.nodes[node]['out_degree'] = int(out_deg)
        G.nodes[node]['betweenness'] = float(bw)
        G.nodes[node]['size'] = float(size)
        G.nodes[node]['title'] = tooltip

    return G


def get_network_metrics(G):
    n_nodes = G.number_of_nodes()
    n_edges = G.number_of_edges()
    if n_nodes == 0:
        return {
            'nodes': 0, 'edges': 0, 'density': 0,
            'avg_degree': 0, 'top_in_degree': [], 'top_betweenness': []
        }

    density = round(nx.density(G), 5)
    degrees = [d for _, d in G.degree()]
    avg_degree = round(float(np.mean(degrees)), 2) if degrees else 0.0

    top_in = sorted(G.nodes(data=True), key=lambda x: x[1].get('in_degree', 0), reverse=True)[:10]
    top_bw = sorted(G.nodes(data=True), key=lambda x: x[1].get('betweenness', 0), reverse=True)[:10]

    return {
        'nodes': n_nodes,
        'edges': n_edges,
        'density': density,
        'avg_degree': avg_degree,
        'top_in_degree': top_in,
        'top_betweenness': top_bw
    }


def generate_pyvis_html(G, height="620px", mode='sentiment'):
    net = Network(height=height, width="100%", bgcolor="#0F172A", font_color="#F8FAFC", directed=True)

    for node, data in G.nodes(data=True):
        clean_node = f"@{str(node).strip().lstrip('@')}"
        net.add_node(
            node,
            label=clean_node,
            title=data.get('title', node),
            color=data.get('color', '#64748B'),
            size=data.get('size', 15),
            font={'color': '#F8FAFC', 'size': 11, 'face': 'Inter'},
            borderWidth=2,
            borderWidthSelected=4,
        )

    for u, v, data in G.edges(data=True):
        edge_color = 'rgba(245, 158, 11, 0.35)' if data.get('edge_type') == 'co_amplification' else 'rgba(148, 163, 184, 0.25)'
        net.add_edge(u, v, value=data.get('weight', 1), color=edge_color)

    net.set_options("""
    var options = {
      "nodes": { "borderWidth": 1.5, "shadow": true },
      "edges": {
        "color": { "inherit": false },
        "smooth": { "type": "continuous" },
        "arrows": { "to": { "enabled": true, "scaleFactor": 0.5 } }
      },
      "physics": {
        "forceAtlas2Based": {
          "gravitationalConstant": -60,
          "centralGravity": 0.015,
          "springLength": 110,
          "springConstant": 0.06
        },
        "maxVelocity": 40,
        "solver": "forceAtlas2Based",
        "timestep": 0.35,
        "stabilization": { "iterations": 120 }
      },
      "interaction": { "hover": true, "tooltipDelay": 150, "zoomView": true, "navigationButtons": true }
    }
    """)
    return net.generate_html()


def export_gephi_gexf(G, filepath):
    clean_G = G.copy()
    for _, data in clean_G.nodes(data=True):
        if 'title' in data:
            del data['title']
    nx.write_gexf(clean_G, filepath)
    return filepath
