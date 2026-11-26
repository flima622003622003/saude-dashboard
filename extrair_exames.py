#!/usr/bin/env python3
"""
extrair_exames.py
-----------------
Lê os PDFs da pasta ./exames/ e gera exames_data.json.
Aproveita o histórico embutido nos laudos evolutivos do laboratório —
um único PDF já carrega todas as medições anteriores com datas exatas.

Nomeie os PDFs como: mes_ano.pdf
Exemplos: agosto_2025.pdf, marco_2026.pdf, novembro_2022.pdf
"""

import json, re, zipfile
from pathlib import Path
from datetime import datetime

EXAMES_DIR  = Path("exames")
OUTPUT_FILE = Path("exames_data.json")

MESES = {
    'janeiro':1,'fevereiro':2,'marco':3,'março':3,'abril':4,'maio':5,'junho':6,
    'julho':7,'agosto':8,'setembro':9,'outubro':10,'novembro':11,'dezembro':12,
    'jan':1,'fev':2,'mar':3,'abr':4,'mai':5,'jun':6,
    'jul':7,'ago':8,'set':9,'out':10,'nov':11,'dez':12,
}

# ─── Leitura de texto ────────────────────────────────────────────────────────

def read_zip_pdf(path):
    txt = ""
    with zipfile.ZipFile(path) as z:
        files = sorted([f for f in z.namelist() if f.endswith('.txt')],
                       key=lambda x: int(x.replace('.txt','')) if x.replace('.txt','').isdigit() else 0)
        for f in files:
            with z.open(f) as fp:
                txt += fp.read().decode('utf-8', errors='replace') + "\n"
    return txt

def read_native_pdf(path):
    try:
        import fitz
        doc = fitz.open(str(path))
        txt = "".join(p.get_text() + "\n" for p in doc)
        doc.close()
        return txt
    except Exception as e:
        print(f"  Erro PDF nativo: {e}")
        return ""

def read_pdf(path):
    return read_zip_pdf(path) if zipfile.is_zipfile(path) else read_native_pdf(path)

# ─── Parse de data dd/mm/yyyy → (ano, mes) ──────────────────────────────────

def parse_date_str(s):
    """'11/03/2026' → (2026, 3)"""
    m = re.match(r'(\d{2})/(\d{2})/(\d{4})', s.strip())
    if m:
        return int(m.group(3)), int(m.group(2))
    return None, None

def date_label(ano, mes):
    meses = ['jan','fev','mar','abr','mai','jun','jul','ago','set','out','nov','dez']
    return f"{meses[mes-1]}/{str(ano)[2:]}"

def date_key(ano, mes):
    return f"{ano}-{mes:02d}"

# ─── Extração do histórico embutido no laudo ─────────────────────────────────

def extract_history(text):
    """
    Retorna dict: { '2026-03': {'glicose': 101.52, 'hba1c': 5.70, ...}, ... }
    Aproveita as tabelas evolutivas e linhas 'Resultados anteriores' do laudo.
    """
    history = {}  # date_key -> {marker -> value}

    def add(dk, marker, val):
        if dk not in history:
            history[dk] = {}
        if marker not in history[dk]:   # primeiro valor encontrado vence
            history[dk][marker] = val

    def flt(s):
        try:
            return float(s.replace(',','.').replace(' ',''))
        except:
            return None

    lines = text.split('\n')

    # ── 1. Tabelas com cabeçalho de datas ────────────────────────────────────
    # Ex: "HEMOGRAMA 11/03/2026 13/08/2025 11/03/2024 ..."
    # seguidas de linhas como "GLICOSE 101,52 98,56 88,30 ..."

    TABLE_HEADERS = {}  # nome_secao -> [date_keys ordenados]
    current_dates = []

    DATE_HEADER_RE = re.compile(
        r'^(HEMOGRAMA|LIPIDOGRAMA|Exames|BIOQUÍMICA|URINA)\s+'
        r'((?:\d{2}/\d{2}/\d{4}\s*)+)', re.IGNORECASE)

    MARKER_MAP = {
        'GLICOSE':               'glicose',
        'HEMOGLOBINA GLICADA':   'hba1c',
        'ERITRÓCITOS':           'eritrocitos',
        'HEMOGLOBINA':           'hemoglobina',
        'HEMATÓCRITO':           'hematocrito',
        'LEUCÓCITOS':            'leucocitos',
        'PLAQUETAS':             'plaquetas',
        'TRIGLICERÍDEOS':        'triglicerideos',
        'COLESTEROL TOTAL':      'colesterol_total',
        'COLESTEROL HDL':        'hdl',
        'HDL COLESTEROL':        'hdl',
        'LDL COLESTEROL':        'ldl',
        'VLDL COLESTEROL':       'vldl',
        'COLESTEROL NÃO-HDL':    'nao_hdl',
        'AST (TGO)':             'ast',
        'ALT (TGP)':             'alt',
        'GAMA GLUTAMIL':         'ggt',
        'CPK':                   'cpk',
        'CREATININA':            'creatinina',
        'UREIA':                 'ureia',
        'VITAMINA D':            'vitamina_d',
        'VITAMINA B12':          'vitamina_b12',
        'TSH':                   'tsh',
        'PSA TOTAL':             'psa_total',
        'ÁCIDO ÚRICO':           'acido_urico',
        'FERRITINA':             'ferritina',
        'POTÁSSIO':              'potassio',
        'SÓDIO':                 'sodio',
    }

    i = 0
    while i < len(lines):
        line = lines[i].strip()

        # Detecta cabeçalho de tabela
        m = DATE_HEADER_RE.match(line)
        if m:
            current_dates = []
            for ds in re.findall(r'\d{2}/\d{2}/\d{4}', m.group(2)):
                ano, mes = parse_date_str(ds)
                if ano:
                    current_dates.append(date_key(ano, mes))
            i += 1
            continue

        # Lê linha de marcador quando temos datas no contexto
        if current_dates:
            for raw, marker in MARKER_MAP.items():
                if line.upper().startswith(raw.upper()):
                    nums = re.findall(r'[\d]+[,\.][\d]+', line)
                    for j, dk in enumerate(current_dates):
                        if j < len(nums):
                            v = flt(nums[j])
                            if v is not None:
                                add(dk, marker, v)
                    break

        i += 1

    # ── 2. Linhas "Resultados anteriores: dd/mm/yyyy - val | ..." ────────────
    PREV_RE = re.compile(
        r'(?:Resultados anteriores|anteriores)\s*:\s*'
        r'((?:\d{2}/\d{2}/\d{4}\s*-\s*[\d,\.]+\s*\|?\s*)+)',
        re.IGNORECASE)

    INLINE_RE = re.compile(
        r'(\d{2}/\d{2}/\d{4})\s*-\s*([\d,\.]+)')

    # Detecta qual marcador está associado a cada bloco "Resultados anteriores"
    PREV_CONTEXT = {
        'HbA1c':                 'hba1c',
        'Glicemia Média':        'glicemia_media_estimada',
        'AST':                   'ast',
        'ALT':                   'alt',
        'GGT':                   'ggt',
        'Vitamina D':            'vitamina_d',
        'Vitamina B12':          'vitamina_b12',
        'Ferro':                 'ferro',
        'Ferritina':             'ferritina',
        'CPK':                   'cpk',
        'TSH':                   'tsh',
        'PSA':                   'psa_total',
        'Ácido Úrico':           'acido_urico',
        'Creatinina':            'creatinina',
        'eTFG':                  'etfg',
        'Albumina':              'albumina_creatinina',
    }

    for i, line in enumerate(lines):
        m = PREV_RE.search(line)
        if not m:
            continue
        # Tenta identificar o marcador pelas linhas próximas
        context_window = '\n'.join(lines[max(0,i-5):i+2])
        marker = None
        for ctx, mk in PREV_CONTEXT.items():
            if ctx.lower() in context_window.lower():
                marker = mk
                break
        if not marker:
            continue
        for ds, vs in INLINE_RE.findall(m.group(1)):
            ano, mes = parse_date_str(ds)
            if ano:
                v = flt(vs)
                if v is not None:
                    add(date_key(ano, mes), marker, v)

    # ── 3. Linhas inline HbA1c/Glicemia: "dd/mm/yyyy - val | ..." ───────────
    # Ex: "20/02/2026 - 5,80 | 13/08/2025 - 5,90 | ..."
    PURE_INLINE_RE = re.compile(
        r'^(?:(\d{2}/\d{2}/\d{4})\s*-\s*([\d,\.]+)\s*\|?\s*){2,}')

    for i, line in enumerate(lines):
        line = line.strip()
        if not PURE_INLINE_RE.match(line):
            continue
        pairs = INLINE_RE.findall(line)
        if len(pairs) < 2:
            continue
        # Determina marcador pelo contexto
        context_window = '\n'.join(lines[max(0,i-8):i+2])
        marker = None
        for ctx, mk in PREV_CONTEXT.items():
            if ctx.lower() in context_window.lower():
                marker = mk
                break
        if not marker:
            continue
        for ds, vs in pairs:
            ano, mes = parse_date_str(ds)
            if ano:
                v = flt(vs)
                if v is not None:
                    add(date_key(ano, mes), marker, v)

    # ── 4. Valores pontuais do exame atual (laudo individual) ────────────────
    SINGLE_RE = {
        'glicose':               [r'GLICEMIA EM JEJUM\s+([\d,\.]+)', r'GLICOSE\s+([\d,\.]+)(?:\s|$)', r'Glicose Basal[.\s]+:[\s]*([\d,\.]+)'],
        'amilase':               [r'AMILASE\s+([\d,\.]+)\s*U', r'^AMILASE\s+([\d,\.]+)'],
        'lipase':                [r'LIPASE\s+([\d,\.]+)\s*U', r'^LIPASE\s+([\d,\.]+)'],
        'lactose_basal':         [r'Glicose Basal[.\s]+:\s*([\d,\.]+)'],
        'lactose_30min':         [r'Glicose 30\s*Minutos[^:]+:\s*([\d,\.]+)', r'Glicose 30 Minutos[^:]+:\s*([\d,\.]+)'],
        'lactose_60min':         [r'Glicose 60\s*Minutos[^:]+:\s*([\d,\.]+)', r'Glicose 60 Minutos[^:]+:\s*([\d,\.]+)'],
        'anti_transglutaminase_iga': [r'ANTI TRANSGLUTAMINASE.*?(?:Inferior a\s+)?([\d,\.]+)\s*U/mL'],
        'anti_endomisio_iga':    [r'IGA\n(N\u00e3o Reagente|N\xc3\xa3o Reagente|N.o Reagente|Reagente)'],
        'hba1c':                 [r'HEMOGLOBINA GLICADA \(A1C\)\s+([\d,\.]+)', r'HEMOGLOBINA GLICADA\s+([\d,\.]+)'],
        'glicemia_media_estimada':[r'Glicemia M[eé]dia Estimada\s+([\d,\.]+)'],
        'ttgo_basal':            [r'Glicemia Basal\s*[:\s]+([\d,\.]+)'],
        'ttgo_60min':            [r'Glicemia 60 minutos[^:]*:\s*([\d,\.]+)', r'TTGO.*?60.*?:\s*([\d,\.]+)'],
        'ttgo_120min':           [r'Glicemia 120 minutos[^:]*:\s*([\d,\.]+)'],
        'lpa':                   [r'LIPOPROTE[IÍ]NA \(a\)\s+([\d,\.]+)'],
        'apo_a1':                [r'APOLIPOPROTE[IÍ]NA A.1\s+([\d,\.]+)'],
        'apo_b':                 [r'APOLIPOPROTE[IÍ]NA B\s+([\d,\.]+)'],
        'etfg':                  [r'eTFG.*?([\d,\.]+)\s*mL'],
        'albumina_creatinina':   [r'Rela[çc][ãa]o Albumina/Creatinina\s+([\d,\.]+)'],
        'acido_folico':          [r'[AÁ]CIDO F[OÓ]LICO\s+([\d,\.]+)'],
        't4_livre':              [r'T4 LIVRE.*?([\d,\.]+)\s*ng'],
        't3_livre':              [r'T3 L.*?TRIIODOTIRONINA.*?([\d,\.]+)\s*pg'],
        'pcr_ultrasensivel':     [r'PCR ULTRA SENS[IÍ]VEL\s+(?:Menor que\s+)?([\d,\.]+)'],
        'vhs':                   [r'Velocidade de Hemossedimenta[çc][ãa]o\s+([\d,\.]+)'],
        'ferro':                 [r'FERRO\s+S[EÉ]RICO\s+([\d,\.]+)', r'\bFERRO\b\s+([\d,\.]+)'],
        'amilase':               [r'AMILASE\s+([\d,\.]+)\s*U/L', r'AMILASE\s+([\d,\.]+)'],
        'lipase':                [r'LIPASE\s+([\d,\.]+)\s*U/L', r'LIPASE\s+([\d,\.]+)'],
        'lactose_basal':         [r'Glicose Basal\s*\.+:\s*([\d,\.]+)'],
        'lactose_30min':         [r'Glicose 30\nMinutos após estímulo\s*\.+:\s*([\d,\.]+)',
                                  r'Glicose 30\s+Minutos após estímulo\s*\.+:\s*([\d,\.]+)'],
        'lactose_60min':         [r'Glicose 60\nMinutos após estímulo\s*\.+:\s*([\d,\.]+)',
                                  r'Glicose 60\s+Minutos após estímulo\s*\.+:\s*([\d,\.]+)'],
        'anti_transglutaminase_iga': [r'ANTI TRANSGLUTAMINASE.*?Inferior a\s*([\d,\.]+)', r'ANTI TRANSGLUTAMINASE[^\n]*([\d,\.]+)\s*U/mL'],
    }

    def exflt(t, pats):
        for p in pats:
            m = re.search(p, t, re.IGNORECASE | re.DOTALL)
            if m:
                try: return float(m.group(1).replace(',','.'))
                except: pass
        return None

    # Detecta data principal do exame (vários formatos do Lab Cedro)
    main_date = None
    # Formato: "Data/Hora da Coleta: 28/05/2026 - 07:07" ou "Data/Hora da Coleta: 28/05/2026"
    # Também: "Data/Hora de coleta: 28/05/2026"
    m = re.search(r'Data/Hora d[ae] [Cc]oleta:\s*(\d{2}/\d{2}/\d{4})', text)
    if not m:
        # Tenta pegar a primeira data da tabela de resultados (linha "Exames DD/MM/YYYY ...")
        m = re.search(r'Exames\s+(\d{2}/\d{2}/\d{4})', text)
    if m:
        ano, mes = parse_date_str(m.group(1))
        if ano:
            main_date = date_key(ano, mes)

    if main_date:
        for marker, pats in SINGLE_RE.items():
            v = exflt(text, pats)
            if v is not None:
                add(main_date, marker, v)

    # Anti-endomísio (resultado qualitativo: 0=Não Reagente, 1=Reagente)
    m_end = re.search(r'ANTI ENDOMÍSIO.*?(Não Reagente|Reagente)', text, re.DOTALL|re.IGNORECASE)
    if m_end and main_date:
        val_end = 0 if 'não' in m_end.group(1).lower() else 1
        add(main_date, 'anti_endomisio_iga', val_end)

    # ── 5. Médico solicitante ─────────────────────────────────────────────────
    sol = re.search(r'SOLICITANTE:\s*([^\r\n]+)', text)
    solicitante = sol.group(1).split('UNIDADE')[0].strip() if sol else None

    return history, solicitante

# ─── PDFs escaneados (só imagem): OCR com Tesseract ─────────────────────────
#
# O laudo evolutivo vem em tabelas: uma linha de cabeçalho com as datas e,
# abaixo, uma linha por exame. O OCR devolve a posição de cada palavra, então
# cada valor é ligado à coluna de data que fica acima dele. Assim "--"
# (exame não feito naquela data) não desalinha nada.

OCR_MARKERS = {
    'HEMOGLOBINA GLICADA': 'hba1c',
    'GLICOSE':             'glicose',
    'GLICEMIA':            'glicose',
    'ERITROCITOS':         'eritrocitos',
    'HEMOGLOBINA':         'hemoglobina',
    'HEMATOCRITO':         'hematocrito',
    'LEUCOCITOS':          'leucocitos',
    'PLAQUETAS':           'plaquetas',
    'TRIGLICERIDEOS':      'triglicerideos',
    'COLESTEROL TOTAL':    'colesterol_total',
    'COLESTEROL HDL':      'hdl',
    'HDL COLESTEROL':      'hdl',
    'LDL COLESTEROL':      'ldl',
    'COLESTEROL LDL':      'ldl',
    'VLDL COLESTEROL':     'vldl',
    'COLESTEROL VLDL':     'vldl',
    'COLESTEROL NAO HDL':  'nao_hdl',
    'AST':                 'ast',
    'TGO':                 'ast',
    'ALT':                 'alt',
    'TGP':                 'alt',
    'GAMA GLUTAMIL':       'ggt',
    'GGT':                 'ggt',
    'CPK':                 'cpk',
    'CREATININA':          'creatinina',
    'UREIA':               'ureia',
    'VITAMINA D':          'vitamina_d',
    'VITAMINA B12':        'vitamina_b12',
    'TSH':                 'tsh',
    'T4 LIVRE':            't4_livre',
    'T3 LIVRE':            't3_livre',
    'PSA TOTAL':           'psa_total',
    'ACIDO URICO':         'acido_urico',
    'ACIDO FOLICO':        'acido_folico',
    'FERRITINA':           'ferritina',
    'FERRO':               'ferro',
    'POTASSIO':            'potassio',
    'SODIO':               'sodio',
}

# Tabelas que não são lidas (ex.: urina tem "Glicose", "Hemoglobina",
# "Leucócitos" com outro significado).
OCR_SKIP_SECTIONS = ('URINA',)

DATE_TOKEN_RE = re.compile(r'(\d{2})/(\d{2})/(\d{4})')


def _norm(s):
    """Maiúsculas, sem acento e sem pontuação: 'Colesterol Não-HDL' → 'COLESTEROL NAO HDL'."""
    import unicodedata
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode()
    return re.sub(r'[^A-Z0-9]+', ' ', s.upper()).strip()


def _num_br(tok):
    """Número no formato brasileiro: '6.830,00' → 6830.0, '219.000' → 219000.0, '13,80' → 13.8."""
    tok = tok.strip().strip('|').replace(' ', '')
    if not re.fullmatch(r'\d[\d.,]*\d|\d', tok):
        return None
    seps = [m.start() for m in re.finditer(r'[.,]', tok)]
    if not seps:
        return float(tok)
    last = seps[-1]
    decimais = len(tok) - last - 1
    inteiro = re.sub(r'[.,]', '', tok[:last])
    if decimais == 3:   # separador de milhar: '219.000', '6.830'
        return float(inteiro + tok[last + 1:])
    return float(f"{inteiro}.{tok[last + 1:]}")


# Unidades usadas no exames_data.json (mil/mm³ para leucócitos e plaquetas)
def _ajusta_unidade(marker, v):
    if marker == 'leucocitos' and v > 100:
        return v / 1000
    if marker == 'plaquetas' and v > 2000:
        return v / 1000
    return v


_OCR_ENGINE = None

def _ocr_engine():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR
        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def ocr_disponivel():
    try:
        _ocr_engine()
        return True
    except Exception:
        return False


def _ocr_palavras(page):
    """Renderiza a página e devolve os trechos de texto com posição: [(texto, x0, y0, x1, y1)]."""
    import numpy as np
    pix = page.get_pixmap(dpi=200)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3]
    res, _ = _ocr_engine()(img)
    words = []
    for box, txt, conf in res or []:
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        words.append((txt.strip(), min(xs), min(ys), max(xs), max(ys)))
    return words


def _inclinacao(words):
    """Inclinação da foto (dy/dx), medida entre trechos vizinhos na mesma linha."""
    amostras = []
    centros = [((w[1] + w[3]) / 2, (w[2] + w[4]) / 2, w[4] - w[2]) for w in words]
    for xa, ya, ha in centros:
        vizinhos = [(xb - xa, yb - ya) for xb, yb, _ in centros
                    if 60 < xb - xa < 250 and abs(yb - ya) < ha * 0.6]
        if vizinhos:
            dx, dy = min(vizinhos)
            amostras.append(dy / dx)
    if not amostras:
        return 0.0
    amostras.sort()
    return amostras[len(amostras) // 2]


def _agrupa_linhas(words):
    """Agrupa trechos na mesma altura em linhas (corrigindo foto torta), da esquerda p/ direita."""
    if not words:
        return []
    alturas = sorted(w[4] - w[2] for w in words)
    tol = max(alturas[len(alturas) // 2] * 0.45, 6)
    k = _inclinacao(words)
    linhas = []
    for w in sorted(words, key=lambda w: (w[2] + w[4]) / 2 - k * (w[1] + w[3]) / 2):
        yc = (w[2] + w[4]) / 2 - k * (w[1] + w[3]) / 2
        if linhas and abs(linhas[-1]['yc'] - yc) <= tol:
            linhas[-1]['words'].append(w)
            n = len(linhas[-1]['words'])
            linhas[-1]['yc'] += (yc - linhas[-1]['yc']) / n
        else:
            linhas.append({'yc': yc, 'words': [w]})
    return [sorted(l['words'], key=lambda w: w[1]) for l in linhas]


def extract_scanned(path):
    """Lê um laudo escaneado. Retorna (history, solicitante) como extract_history."""
    import fitz
    history, solicitante = {}, None
    doc = fitz.open(str(path))
    for page in doc:
        colunas = None        # [(x_centro, date_key)] da tabela atual
        pular = False
        titulo_anterior = ''
        x_inicio_valores = 0
        for linha in _agrupa_linhas(_ocr_palavras(page)):
            texto = ' '.join(w[0] for w in linha)

            if 'SOLICITANTE' in texto.upper():
                nome = re.split(r'SOLICITANTE\s*:?', texto, flags=re.IGNORECASE)[-1]
                nome = re.sub(r'\s+', ' ', re.sub(r'[^A-Za-zÀ-ú ]', ' ', nome)).strip().upper()
                # Cada página repete o nome; fica a leitura com mais palavras separadas
                if nome and (solicitante is None or nome.count(' ') > solicitante.count(' ')):
                    solicitante = nome

            datas = [(w, DATE_TOKEN_RE.search(w[0])) for w in linha]
            datas = [(w, m) for w, m in datas if m]
            if len(datas) >= 2:   # cabeçalho de tabela
                colunas = [((w[1] + w[3]) / 2, f"{m.group(3)}-{m.group(2)}") for w, m in datas]
                x_inicio_valores = min(w[1] for w, _ in datas)
                rotulo = _norm(' '.join(w[0] for w in linha if w[3] < x_inicio_valores))
                pular = any(s in rotulo or s in titulo_anterior for s in OCR_SKIP_SECTIONS)
                continue
            if not re.search(r'\d', texto):
                titulo_anterior = _norm(texto)   # ex.: "SUMARIO DE URINA" numa linha só
                if any(s in titulo_anterior for s in OCR_SKIP_SECTIONS):
                    pular = True
                continue
            if not colunas or pular:
                continue

            margem = (colunas[1][0] - colunas[0][0]) / 2 if len(colunas) > 1 else 100
            rotulo = _norm(' '.join(w[0] for w in linha if (w[1] + w[3]) / 2 < colunas[0][0] - margem))
            # Compara sem espaços: o OCR às vezes junta "PSA TOTAL" → "PSATOTAL"
            rotulo_js = rotulo.replace(' ', '')
            marker = None
            for chave in sorted(OCR_MARKERS, key=len, reverse=True):
                if rotulo_js.startswith(chave.replace(' ', '')):
                    marker = OCR_MARKERS[chave]
                    break
            if not marker:
                continue

            for w in linha:
                xc = (w[1] + w[3]) / 2
                if xc < colunas[0][0] - margem:
                    continue
                v = _num_br(w[0])
                if v is None:
                    continue
                xcol, dk = min(colunas, key=lambda c: abs(c[0] - xc))
                if abs(xcol - xc) > margem:
                    continue
                history.setdefault(dk, {}).setdefault(marker, _ajusta_unidade(marker, v))
    doc.close()
    return history, solicitante


# ─── Parse nome do arquivo → data ────────────────────────────────────────────

def parse_filename_date(filename):
    stem = Path(filename).stem.lower().replace('-','_')
    parts = stem.split('_')
    for part in parts:
        if part in MESES:
            mes = MESES[part]
            for other in parts:
                if other != part and other.isdigit() and len(other) == 4:
                    return date_key(int(other), mes), mes, int(other)
    nums = [p for p in parts if p.isdigit()]
    if len(nums) == 2:
        a, b = int(nums[0]), int(nums[1])
        year, month = (a, b) if a > 12 else (b, a)
        return date_key(year, month), month, year
    return None, None, None

# ─── Main ────────────────────────────────────────────────────────────────────

def main():
    if not EXAMES_DIR.exists():
        print(f"Pasta '{EXAMES_DIR}' não encontrada.")
        return

    pdf_files = sorted(EXAMES_DIR.glob("*.pdf"))
    if not pdf_files:
        print("Nenhum PDF encontrado em ./exames/")
        return

    # Acumula todos os dados históricos de todos os PDFs
    all_data   = {}   # date_key -> dados
    solicitantes = {} # date_key -> nome médico
    file_dates = {}   # date_key -> nome do arquivo que o originou

    for pdf_path in pdf_files:
        dk, mes, ano = parse_filename_date(pdf_path.name)
        print(f"📄 Lendo {pdf_path.name}", end="")

        text = read_pdf(pdf_path)
        datas_medico = None
        if text.strip():
            history, solicitante = extract_history(text)
        elif ocr_disponivel():
            print(" (escaneado, lendo com OCR)", end="")
            history, solicitante = extract_scanned(pdf_path)
            dk = None   # a data vem do conteúdo, não do nome do arquivo
            if history:
                file_dates.setdefault(max(history), pdf_path.name)
                datas_medico = [max(history)]
        else:
            print(f" → ⚠ PDF escaneado: instale o Tesseract (OCR) para ler.")
            continue

        # Marca o arquivo de origem para cada data
        if dk and dk not in file_dates:
            file_dates[dk] = pdf_path.name

        for date_k, dados in history.items():
            if date_k not in all_data:
                all_data[date_k] = {}
            for marker, val in dados.items():
                if marker not in all_data[date_k]:
                    all_data[date_k][marker] = val

        if solicitante:
            # Propaga o médico para as datas extraídas deste PDF. No escaneado,
            # só para o exame atual (o histórico veio de outros médicos).
            for date_k in (datas_medico or history.keys()):
                if date_k not in solicitantes:
                    solicitantes[date_k] = solicitante

        print(f" → {len(history)} datas extraídas: {', '.join(sorted(history.keys()))}")

    # Junta dados transcritos à mão (PDFs escaneados, sem texto)
    manual_path = Path(__file__).parent / "exames_manual.json"
    if manual_path.exists():
        with open(manual_path, encoding='utf-8') as f:
            manual = json.load(f)
        for entry in manual:
            dk = entry["label"]
            all_data.setdefault(dk, {})
            # Valores manuais têm prioridade: servem para corrigir erro de OCR
            all_data[dk].update(entry.get("dados", {}))
            if entry.get("solicitante") and dk not in solicitantes:
                solicitantes[dk] = entry["solicitante"]
            if entry.get("arquivo") and dk not in file_dates:
                file_dates[dk] = entry["arquivo"]
        print(f"✍ Dados manuais: {', '.join(e['label'] for e in manual)}")

    if not all_data:
        print("Nenhum dado extraído.")
        return

    # Monta lista ordenada cronologicamente
    results = []
    for dk in sorted(all_data.keys()):
        ano  = int(dk[:4])
        mes  = int(dk[5:])
        results.append({
            "label":       dk,
            "mes":         mes,
            "ano":         ano,
            "arquivo":     file_dates.get(dk, "histórico"),
            "solicitante": solicitantes.get(dk, ""),
            "dados":       all_data[dk],
        })

    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    print(f"\n✅ Gerado: {OUTPUT_FILE} ({len(results)} datas: {', '.join(e['label'] for e in results)})")

if __name__ == "__main__":
    main()
