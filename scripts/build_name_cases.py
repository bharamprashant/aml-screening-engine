"""Builds the name-matching test data: tests/data/watchlist_names.json and tests/data/name_cases.csv.

Listed names are public sanctions/PEP-style designations or invented names; queries are generated
variants (typos, scripts, word order, titles, legal forms...) with the expected outcome:
  Y = must be retrieved as a candidate (name similarity >= retrieval threshold)
  N = must NOT be retrieved
  G = known gap: measured and reported, not enforced
Run:  python scripts/build_name_cases.py
"""
import csv
import json
import re
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "tests" / "data"

# id: (type, [listed names; first is primary; others are aliases / native-script names])
E = {
 "P01": ("person", ["Osama bin Laden", "Usama bin Ladin", "أسامة بن لادن"]),
 "P02": ("person", ["Ayman al-Zawahiri", "أيمن الظواهري"]),
 "P03": ("person", ["Hafiz Muhammad Saeed", "حافظ محمد سعید"]),
 "P04": ("person", ["Vladimir Putin", "Владимир Путин"]),
 "P05": ("person", ["Kim Jong Un", "김정은", "金正恩"]),
 "P06": ("person", ["Xi Jinping", "习近平"]),
 "P07": ("person", ["Nicolas Maduro Moros"]),
 "P08": ("person", ["Alexander Lukashenko", "Aliaksandr Lukashenka", "Александр Лукашенко"]),
 "P09": ("person", ["Sergei Lavrov", "Сергей Лавров"]),
 "P10": ("person", ["Bashar al-Assad", "بشار الأسد"]),
 "P11": ("person", ["Ali Hosseini Khamenei", "علی خامنه‌ای"]),
 "P12": ("person", ["Dmitry Medvedev", "Дмитрий Медведев"]),
 "P13": ("person", ["Yevgeny Prigozhin", "Евгений Пригожин"]),
 "P14": ("person", ["Hassan Nasrallah", "حسن نصر الله"]),
 "P15": ("person", ["Mohamed Abdelrahman Hassan Ali", "محمد عبد الرحمن حسن علي"]),
 "P16": ("person", ["Fatima Zahra Benali"]),
 "P17": ("person", ["Jose Luis Rodriguez Garcia"]),
 "P18": ("person", ["Giovanni Battista Rossi"]),
 "P19": ("person", ["Jean-Pierre Dubois"]),
 "P20": ("person", ["Hans-Joachim Müller"]),
 "P21": ("person", ["Nguyen Van An"]),
 "P22": ("person", ["Tran Thi Hoa"]),
 "P23": ("person", ["Rajesh Kumar Sharma", "राजेश कुमार शर्मा"]),
 "P24": ("person", ["Ahmet Yilmaz"]),
 "P25": ("person", ["Oleksandr Kovalenko", "Олександр Коваленко"]),
 "P26": ("person", ["Ioannis Papadopoulos", "Ιωάννης Παπαδόπουλος"]),
 "P27": ("person", ["Sven Eriksson"]),
 "P28": ("person", ["Björn Åkesson"]),
 "P29": ("person", ["Aleksandar Petrovic", "Александар Петровић"]),
 "P30": ("person", ["Chen Wei", "陈伟"]),
 "P31": ("person", ["Takeshi Yamamoto", "山本 武"]),
 "P32": ("person", ["Min Aung Hlaing"]),
 "P33": ("person", ["William Thompson"]),
 "P34": ("person", ["Michael Petrov"]),
 "P35": ("person", ["Peter Ivanov"]),
 "P36": ("person", ["Mikhail Gorbachev"]),
 "P37": ("person", ["Mehmet Ozturk"]),
 "P38": ("person", ["Yusuf Ibrahim Al-Masri"]),
 "P39": ("person", ["Dariusz Wójcik"]),
 "P40": ("person", ["Ngozi Okonkwo-Eze"]),
 "P41": ("person", ["Carlos Alberto Fernandez de la Vega"]),
 "P42": ("person", ["Anders Jensen"]),
 "P43": ("person", ["Svetlana Ivanovna Kuznetsova", "Светлана Ивановна Кузнецова"]),
 "P44": ("person", ["Abdullah bin Abdulaziz Al Saud", "عبدالله بن عبدالعزيز آل سعود"]),
 "P45": ("person", ["Kwame Nkrumah Mensah"]),
 "O01": ("organisation", ["Wagner Group", "PMC Wagner"]),
 "O02": ("organisation", ["Islamic Revolutionary Guard Corps", "IRGC", "سپاه پاسداران انقلاب اسلامی"]),
 "O03": ("organisation", ["Al-Qaida", "Al Qaeda", "القاعدة"]),
 "O04": ("organisation", ["Rosneft Oil Company", "Роснефть"]),
 "O05": ("organisation", ["Huawei Technologies Co., Ltd.", "华为技术有限公司"]),
 "O06": ("organisation", ["Bank Melli Iran", "بانک ملی ایران"]),
 "O07": ("organisation", ["Hizballah", "Hezbollah", "حزب الله"]),
 "O08": ("organisation", ["Sberbank of Russia PJSC", "Сбербанк России ПАО"]),
 "O09": ("organisation", ["Petroleos de Venezuela, S.A.", "PDVSA"]),
 "O10": ("organisation", ["Al-Shabaab", "حركة الشباب"]),
 "O11": ("organisation", ["Korea Mining Development Trading Corporation", "KOMID"]),
 "O12": ("organisation", ["Nordic Marine Trading AB"]),
 "O13": ("organisation", ["Global Star Shipping FZE"]),
 "O14": ("organisation", ["Tehran Petrochemical Holding Company"]),
}

rows = []
n = 0


def add(cat, q, ent, exp="Y", note=""):
    global n
    n += 1
    rows.append([f"C{n:04d}", cat, q, ent, exp, note])


PART = {"bin", "ibn", "al", "el", "de", "la", "van", "von", "der", "bint", "of", "and"}


def latin(s):
    return s.isascii() or all(ord(c) < 0x250 for c in s)


def typos(name):
    toks = name.split()
    longi = [i for i, t in enumerate(toks) if len(t.strip(".,")) >= 5 and t.lower() not in PART and latin(t)]
    out = []
    for i in (longi[:1] + longi[-1:] if longi else []):
        whole = toks[i]
        parts = re.findall(r"[^\W\d_]+|[\W\d_]+", whole)
        k = max(range(len(parts)), key=lambda x: len(parts[x]) if parts[x][0].isalpha() else 0)
        t = parts[k]
        if len(t) < 4:
            continue
        m = len(t) // 2
        subs = {"a": "e", "e": "a", "i": "e", "o": "u", "u": "o", "n": "m", "m": "n", "s": "z", "z": "s", "d": "t", "t": "d",
                "r": "l", "l": "r", "k": "c", "c": "k", "b": "p", "p": "b", "g": "j", "y": "i", "h": "n", "w": "v", "v": "w"}
        v = {
            "typo_substitution": t[:m] + subs.get(t[m].lower(), "x") + t[m + 1:],
            "typo_deletion": t[:m] + t[m + 1:],
            "typo_insertion": t[:m] + t[m] + t[m:],
            "typo_transposition": t[:m] + t[m + 1] + t[m] + t[m + 2:],
            "typo_first_letter": ("x" if t[0].lower() != "x" else "q") + t[1:],
            "typo_last_letter": t[:-1] + ("s" if t[-1].lower() != "s" else "a"),
        }
        for cat, nt in v.items():
            add(cat, " ".join(toks[:i] + ["".join(parts[:k]) + nt + "".join(parts[k + 1:])] + toks[i + 1:]), None, "Y", f"token {whole!r}")
    return out


for eid, (etype, names) in E.items():
    prim = names[0]
    toks = prim.split()
    # keep entity id on typo rows
    start = len(rows)
    typos(prim)
    for r in rows[start:]:
        r[3] = eid
    # exact and surface variants
    add("exact", prim, eid)
    for a in names[1:]:
        add("exact_alias_or_native_script", a, eid)
    if latin(prim):
        add("case_punct", prim.upper(), eid)
        add("case_punct", prim.lower().replace(" ", "  "), eid)
        add("case_punct", "  " + prim.replace(" ", " , ").replace(" , ", " ", 1) + " ", eid)
        import unicodedata
        stripped = "".join(c for c in unicodedata.normalize("NFKD", prim) if not unicodedata.combining(c))
        if stripped != prim:
            add("diacritics_removed", stripped, eid)
            add("diacritics_added_back", prim, eid)
    if etype == "person" and len([t for t in toks if t.lower() not in PART]) >= 2:
        add("word_order_reversed", " ".join(reversed(toks)), eid)
        add("surname_comma_given", f"{toks[-1]}, {' '.join(toks[:-1])}", eid)
        add("title_prefix", "Dr. " + prim, eid)
        add("title_prefix", "Mr " + prim, eid)
        add("title_prefix", "President " + prim, eid)
    if etype == "person" and len(toks) >= 3 and latin(prim):
        add("middle_name_dropped", f"{toks[0]} {toks[-1]}", eid, "Y", "first + last only")
        add("given_initial", f"{toks[0][0]}. {' '.join(toks[1:])}", eid, "Y", "given name as an initial")

# ---- transliteration and spelling variants (query spelled differently from the listing) ----
V = [
 ("P01", "Oussama Ben Laden", "French spelling"), ("P01", "Usama Bin Ladin", "UN spelling"), ("P01", "Ussama Ibn Laden", ""),
 ("P01", "Osama Bin Ladin", ""), ("P01", "Usamah bin Laden", ""), ("P01", "Осама бен Ладен", "Russian script"),
 ("P01", "Усама бин Ладен", "Russian script"), ("P01", "أسامة بن لادن", "Arabic script"), ("P01", "اسامه بن لادن", "Arabic, Persian letters"),
 ("P02", "Ayman Al Zawahri", ""), ("P02", "Aiman az-Zawahiri", ""), ("P02", "Ayman Zawahiri", ""), ("P02", "Ayman el-Zawahry", ""),
 ("P02", "Айман аз-Завахири", "Russian script"), ("P02", "ايمن الظواهري", "Arabic, no hamza"),
 ("P03", "Hafez Mohammad Said", ""), ("P03", "Hafiz Mohammed Sayeed", ""), ("P03", "Hafiz Muhammad Saeed", ""), ("P03", "حافظ محمد سعيد", "Arabic letters"),
 ("P04", "Wladimir Putin", "German spelling"), ("P04", "Vladimir Poutine", "French"), ("P04", "Vladimiro Putin", "Spanish/Italian"),
 ("P04", "Володимир Путін", "Ukrainian script"), ("P04", "Wladimir Putin", ""), ("P04", "Vladimir Vladimirovich Putin", "with patronymic"),
 ("P04", "Putin Vladimir Vladimirovich", "Russian order with patronymic"),
 ("P05", "Kim Jong-un", "hyphen"), ("P05", "Kim Jong Eun", ""), ("P05", "Kim Jung Un", ""), ("P05", "Kim Jongun", "joined"), ("P05", "Jong Un Kim", "given-first"),
 ("P05", "김 정은", "Hangul with space"), ("P05", "金 正恩", "Hanja with space"),
 ("P06", "Xi Jin Ping", "split"), ("P06", "Jinping Xi", "Western order"), ("P06", "Hsi Chin-ping", "Wade-Giles"), ("P06", "习 近平", "Chinese with space"), ("P06", "習近平", "traditional Chinese"),
 ("P07", "Nicolás Maduro", "dropped second surname"), ("P07", "Nicolas Maduro Moros", ""), ("P07", "Nikolas Maduro Moros", ""),
 ("P08", "Alexander Lukashenka", ""), ("P08", "Aleksandr Lukashenko", ""), ("P08", "Alyaksandr Lukashenka", ""), ("P08", "Alexandr Lukashenko", ""),
 ("P08", "Александр Григорьевич Лукашенко", "with patronymic"), ("P08", "Лукашенко Александр", "surname first"),
 ("P09", "Sergey Lavrov", ""), ("P09", "Serguei Lavrov", "French"), ("P09", "Sergej Lawrow", "German"), ("P09", "Сергей Викторович Лавров", "with patronymic"),
 ("P10", "Bashar Al Assad", ""), ("P10", "Bashar el-Assad", ""), ("P10", "Bachar al-Assad", "French"), ("P10", "Baschar al-Assad", "German"), ("P10", "بشار حافظ الأسد", "with father's name"),
 ("P11", "Ali Khamenei", ""), ("P11", "Ali Khamene'i", ""), ("P11", "Seyyed Ali Khamenei", "title"), ("P11", "Ayatollah Ali Khamenei", "title"), ("P11", "Хаменеи Али", ""),
 ("P12", "Dmitri Medvedev", ""), ("P12", "Dmitriy Medvedev", ""), ("P12", "Dimitri Medvedev", ""), ("P12", "Dmitrij Medwedew", "German"),
 ("P13", "Evgeny Prigozhin", ""), ("P13", "Yevgeniy Prigozhin", ""), ("P13", "Eugene Prigozhin", "English given name"), ("P13", "Yevgeny Prigozin", ""),
 ("P14", "Hasan Nasrallah", ""), ("P14", "Hassan Nasr Allah", "split"), ("P14", "Hassan Nasrullah", ""), ("P14", "Hassan Nasrallah", ""), ("P14", "حسن نصرالله", "joined"),
 ("P15", "Mohammed Abdel Rahman Hassan Ali", ""), ("P15", "Muhammad Abd al-Rahman Hasan Ali", ""), ("P15", "Mohamad Abdulrahman Hasan Aly", ""),
 ("P15", "محمد عبدالرحمن حسن علي", "Arabic"), ("P15", "محمد حسن علي", "Arabic, dropped middle"),
 ("P16", "Fatima Zahra Ben Ali", ""), ("P16", "Fatma Zahra Benali", ""), ("P16", "Fatima Zahra Bin Ali", ""), ("P16", "فاطمة الزهراء بن علي", "Arabic"),
 ("P17", "José Luis Rodríguez García", "accents"), ("P17", "Jose Luis Rodriguez", "one surname"), ("P17", "Jose L. Rodriguez Garcia", ""), ("P17", "Rodriguez Garcia, Jose Luis", ""),
 ("P18", "Giovanni Rossi", ""), ("P18", "Gianni Rossi", "nickname"), ("P18", "Johann Baptist Rossi", "German given names"), ("P18", "Jean-Baptiste Rossi", "French given names"),
 ("P19", "Jean Pierre Dubois", ""), ("P19", "Jean-Pierre Du Bois", ""), ("P19", "Juan Pedro Dubois", "Spanish given names"), ("P19", "Dubois Jean-Pierre", ""),
 ("P20", "Hans Joachim Mueller", "ue for ü"), ("P20", "Hans-Joachim Muller", ""), ("P20", "Hans Joachim Miller", "English form"), ("P20", "Mueller Hans-Joachim", ""),
 ("P21", "Van An Nguyen", "Western order"), ("P21", "Nguyễn Văn An", "Vietnamese diacritics"), ("P21", "Nguyen Van-An", ""), ("P21", "Nguyen An", ""),
 ("P22", "Thi Hoa Tran", ""), ("P22", "Trần Thị Hoa", "Vietnamese diacritics"), ("P22", "Tran Hoa", ""),
 ("P23", "Rajesh Sharma", ""), ("P23", "Rajesh Kumar Sarma", ""), ("P23", "Rajeesh Kumar Sharma", ""), ("P23", "राजेश शर्मा", "Devanagari, no middle"), ("P23", "राजेश कुमार शर्मा", "Devanagari"),
 ("P24", "Ahmed Yilmaz", ""), ("P24", "Ahmet Yılmaz", "dotless i"), ("P24", "Achmed Yilmaz", ""), ("P24", "Ahmad Yilmaz", ""),
 ("P25", "Alexander Kovalenko", "English given name"), ("P25", "Aleksandr Kovalenko", ""), ("P25", "Oleksandr Kovalenko", ""), ("P25", "Олександр Коваленко", "Ukrainian"), ("P25", "Александр Коваленко", "Russian"),
 ("P26", "Yiannis Papadopoulos", "nickname"), ("P26", "John Papadopoulos", "English given name"), ("P26", "Ioannis Papadopulos", ""), ("P26", "Ιωάννης Παπαδόπουλος", "Greek"), ("P26", "Ιωαννης Παπαδοπουλος", "Greek, no accents"),
 ("P27", "Sven Ericsson", ""), ("P27", "Sven Eriksen", ""), ("P27", "Sven Erikson", ""),
 ("P28", "Bjorn Akesson", "no diacritics"), ("P28", "Björn Åkesson", ""), ("P28", "Bjoern Aakesson", "alt spelling"), ("P28", "Bjorn Akeson", ""),
 ("P29", "Aleksandar Petrović", ""), ("P29", "Alexander Petrovic", ""), ("P29", "Aleksander Petrovich", ""), ("P29", "Александар Петровић", "Serbian Cyrillic"),
 ("P30", "Wei Chen", "Western order"), ("P30", "Chen Wai", "Cantonese-style"), ("P30", "陈伟", "Chinese"), ("P30", "陳偉", "traditional Chinese"), ("P30", "Tan Wei", "Hokkien spelling"),
 ("P31", "Yamamoto Takeshi", "Japanese order"), ("P31", "Takeshi Yamamoto", ""), ("P31", "山本武", "kanji, no space"), ("P31", "タケシ ヤマモト", "katakana"),
 ("P32", "Min Aung Hlaing", ""), ("P32", "Min Aung Hlaing", ""), ("P32", "Senior General Min Aung Hlaing", "title"),
 ("P33", "Bill Thompson", "nickname"), ("P33", "Will Thompson", "nickname"), ("P33", "Wilhelm Thompson", "German given name"), ("P33", "Guillermo Thompson", "Spanish given name"), ("P33", "Guillaume Thompson", "French given name"),
 ("P33", "Billy Thomson", "nickname + spelling"),
 ("P34", "Mikhail Petrov", ""), ("P34", "Mihail Petrov", ""), ("P34", "Miguel Petrov", ""), ("P34", "Michel Petrov", ""), ("P34", "Mikael Petrov", ""), ("P34", "Михаил Петров", "Russian"), ("P34", "Mike Petrov", "nickname"),
 ("P35", "Pyotr Ivanov", ""), ("P35", "Petr Ivanov", ""), ("P35", "Pedro Ivanov", ""), ("P35", "Pierre Ivanov", ""), ("P35", "Pjotr Iwanow", "German"), ("P35", "Пётр Иванов", "Russian"), ("P35", "Петр Иванов", "Russian, no diaeresis"),
 ("P36", "Michael Gorbachev", "English given name"), ("P36", "Mikhail Gorbatchev", "French"), ("P36", "Michail Gorbatschow", "German"), ("P36", "Mikhail Sergeyevich Gorbachev", "with patronymic"),
 ("P37", "Muhammed Ozturk", ""), ("P37", "Mehmet Öztürk", "Turkish letters"), ("P37", "Mohammed Ozturk", ""), ("P37", "Mehmed Ozturk", ""),
 ("P38", "Youssef Ibrahim Al Masri", ""), ("P38", "Yusuf Ibrahim El-Masry", ""), ("P38", "Joseph Abraham Al-Masri", "English given names"), ("P38", "Yousuf Ebrahim Almasri", ""),
 ("P39", "Dariusz Wojcik", "no diacritics"), ("P39", "Dariusz Vojcik", "phonetic"), ("P39", "Darius Wojcik", ""), ("P39", "Dariusz Wójcik", ""),
 ("P40", "Ngozi Okonkwo", "dropped second surname"), ("P40", "Ngozi Okonkwo Eze", "no hyphen"), ("P40", "Ngozi Eze-Okonkwo", "swapped"),
 ("P41", "Carlos Fernandez de la Vega", ""), ("P41", "Carlos Alberto Fernández", ""), ("P41", "Carlos A. Fernandez Delavega", ""), ("P41", "Karlos Fernandez de la Vega", ""),
 ("P42", "Anders Jenssen", ""), ("P42", "Anders Jansen", ""), ("P42", "Andreas Jensen", "given-name variant"), ("P42", "Andrew Jensen", "English given name"),
 ("P43", "Svetlana Kuznetsova", ""), ("P43", "Svetlana Kuznecova", ""), ("P43", "Svetlana Kouznetsova", "French"), ("P43", "Swetlana Kusnezowa", "German"), ("P43", "Светлана Кузнецова", "Russian, no patronymic"),
 ("P44", "Abdullah bin Abdul Aziz Al-Saud", ""), ("P44", "Abdallah ibn Abd al-Aziz Al Saud", ""), ("P44", "Abdulla bin Abdulaziz Al Saud", ""), ("P44", "عبد الله بن عبد العزيز آل سعود", "Arabic, split"),
 ("P44", "King Abdullah bin Abdulaziz Al Saud", "title"),
 ("P45", "Kwame Nkrumah", "dropped surname"), ("P45", "Kwame N. Mensah", ""), ("P45", "Mensah Kwame Nkrumah", ""),
 ("O01", "Wagner", "single word"), ("O01", "Wagner PMC", ""), ("O01", "Private Military Company Wagner", "long form"), ("O01", "Group Wagner", "order"), ("O01", "Vagner Group", "Cyrillic-derived spelling"), ("O01", "Группа Вагнера", "Russian"),
 ("O02", "I.R.G.C.", "acronym with dots"), ("O02", "Islamic Revolutionary Guards Corps", "plural"), ("O02", "Revolutionary Guard Corps Islamic", "order"), ("O02", "Sepah-e Pasdaran-e Enqelab-e Eslami", "Persian transliteration"),
 ("O02", "سپاه پاسداران", "Persian short form"),
 ("O03", "Al Qaida", ""), ("O03", "Al-Qa'ida", ""), ("O03", "Al Qaeda", ""), ("O03", "Alqaeda", "joined"), ("O03", "Al-Qaida Organization", ""), ("O03", "القاعدة", "Arabic"), ("O03", "Аль-Каида", "Russian"),
 ("O04", "Rosneft", "short"), ("O04", "Rosneft Oil Co", "abbrev"), ("O04", "ROSNEFT OIL COMPANY PJSC", "legal form"), ("O04", "Роснефть", "Russian"), ("O04", "Rosneft Oil Company OJSC", ""),
 ("O05", "Huawei Technologies", "no legal form"), ("O05", "HUAWEI TECHNOLOGIES CO LTD", ""), ("O05", "Huawei Technologies Company Limited", "expanded form"), ("O05", "Huawei Tech", "short"), ("O05", "华为技术有限公司", "Chinese"), ("O05", "华为", "Chinese short"), ("O05", "Hua Wei Technologies", "split"),
 ("O06", "Melli Bank Iran", ""), ("O06", "Bank-e Melli Iran", ""), ("O06", "Bank Meli Iran", ""), ("O06", "Bank Melli Iran PLC", ""), ("O06", "بانک ملی ایران", "Persian"), ("O06", "National Bank of Iran", "translation, expected gap"),
 ("O07", "Hizbollah", ""), ("O07", "Hizbullah", ""), ("O07", "Hezbollah", ""), ("O07", "Hisbollah", ""), ("O07", "Hizb Allah", "split"), ("O07", "Хезболла", "Russian"), ("O07", "Party of God", "translation, expected gap"),
 ("O08", "Sberbank", "short"), ("O08", "Sberbank Russia", ""), ("O08", "Sberbank of Russia", ""), ("O08", "Sber Bank", "split"), ("O08", "Сбербанк", "Russian"), ("O08", "SBERBANK OF RUSSIA OJSC", ""),
 ("O09", "PDVSA", "acronym"), ("O09", "Petroleos de Venezuela", "no legal form"), ("O09", "Petróleos de Venezuela SA", "accent"), ("O09", "Petroleos de Venezuela, S. A.", ""), ("O09", "Venezuela Petroleum", "reordered translation"),
 ("O10", "Al Shabaab", ""), ("O10", "Al-Shabab", ""), ("O10", "Alshabaab", ""), ("O10", "Harakat al-Shabaab al-Mujahideen", "full Arabic name"), ("O10", "الشباب", "Arabic short"),
 ("O11", "KOMID", "acronym"), ("O11", "Korea Mining Development Trading Corp", "abbrev"), ("O11", "Korea Mining Development Trading Co", ""), ("O11", "Korean Mining Development Trading Corporation", "adjective"),
 ("O12", "Nordic Marine Trading", "no legal form"), ("O12", "Nordic Marine Trading Aktiebolag", "long form"), ("O12", "Nordic Marine Trading A.B.", "dots"), ("O12", "Nordic Marin Trading AB", "typo"), ("O12", "NORDIC MARINE TRADING LTD", "different legal form"),
 ("O13", "Global Star Shipping", ""), ("O13", "Global Star Shipping FZ-E", ""), ("O13", "Global Star Shipping Free Zone Establishment", "long form"), ("O13", "Globalstar Shipping", "joined"), ("O13", "Global Star Shiping FZE", "typo"),
 ("O14", "Tehran Petrochemical Holding", ""), ("O14", "Tehran Petrochemical Holdings Co", ""), ("O14", "Tehran Petrochemicals Holding Company", "plural"), ("O14", "Teheran Petrochemical Holding Company", "alt spelling"),
]
GAPS = {"Private Military Company Wagner", "Sepah-e Pasdaran-e Enqelab-e Eslami", "Harakat al-Shabaab al-Mujahideen",
        "Tan Wei", "Hsi Chin-ping", "Chen Wai", "山本武", "タケシ ヤマモト", "Alqaeda", "Fatima Zahra Bin Ali", "فاطمة الزهراء بن علي"}
seen = set()
for ent, q, note in V:
    if (ent, q) in seen:
        continue
    seen.add((ent, q))
    add("variant_" + ("script" if not latin(q) else "latin"), q, ent, "G" if ("expected gap" in note or q in GAPS) else "Y", note)

# ---- must NOT match: different people / organisations that look somewhat alike ----
NEG_NEAR = [
 ("P01", "Osama Mahmoud", "shares only given name"), ("P01", "Laden Johansson", "shares only surname"),
 ("P02", "Ayman Khalil", ""), ("P02", "Ahmed Zawahiri Khan", ""), ("P03", "Saeed Ahmad Khan", ""), ("P03", "Hafiz Rehman", ""),
 ("P04", "Vladimir Petrov", ""), ("P04", "Pavel Putin", ""), ("P04", "Vlad Pustin", ""), ("P05", "Kim Min Jun", ""), ("P05", "Kim Jong Hyun", ""), ("P05", "Park Jong Un", ""),
 ("P06", "Xi Lin", ""), ("P06", "Wang Jinping", ""), ("P06", "Li Jinping", ""), ("P07", "Nicolas Sarkozy", ""), ("P07", "Maria Moros", ""),
 ("P08", "Alexander Lukin", ""), ("P08", "Lukas Alexander", ""), ("P09", "Sergei Lavrentiev", ""), ("P09", "Sergei Petrov", ""),
 ("P10", "Bashar Khoury", ""), ("P10", "Basil al-Asadi", ""), ("P11", "Ali Khan", ""), ("P11", "Ali Hosseini", ""), ("P12", "Dmitry Medved", ""), ("P12", "Dmitry Volkov", ""),
 ("P13", "Evgeny Prokhorov", ""), ("P13", "Yevgeny Petrov", ""), ("P14", "Hassan Nasser", ""), ("P14", "Hassan Ibrahim", ""),
 ("P17", "Jose Luis Garcia", "shares given and one surname; ambiguous but below strong"), ("P18", "Giovanni Bianchi", ""), ("P19", "Jean-Paul Dupont", ""),
 ("P20", "Hans Schmidt", ""), ("P21", "Nguyen Van Binh", ""), ("P23", "Rakesh Kumar Verma", ""), ("P24", "Ahmet Kaya", ""), ("P27", "Sven Karlsson", ""),
 ("P30", "Chen Li", ""), ("P31", "Takeshi Tanaka", ""), ("P33", "William Henry Walker", ""), ("P34", "Michael Jordan", ""), ("P35", "Peter Parker", ""),
 ("O01", "Wagner Opera Society", "single shared word, different context"), ("O03", "Al-Jazeera Media", ""), ("O04", "Rosnova Oil Company", ""), ("O05", "Huawei Hardware Store", ""),
 ("O08", "Swedbank AB", ""), ("O09", "Petroleos de Mexico", ""), ("O12", "Nordic Marine Services AB", ""), ("O13", "Global Star Catering FZE", ""),
]
AMBIGUOUS = {"Dmitry Medved", "Jose Luis Garcia", "Ali Hosseini", "Ali Khan", "Nordic Marine Services AB", "Vlad Pustin", "Hassan Ibrahim"}
for ent, q, note in NEG_NEAR:
    if q in AMBIGUOUS:
        add("ambiguous_near_miss", q, ent, "A", "plausibly the same party or a partial name; analysts should see it")
    else:
        add("near_miss_different_party", q, ent, "N", note)

CLEAN = ["Anna Lindqvist", "Erik Johansson", "Maria Garcia", "John Smith", "Sara Ahmed", "Lars Nilsson", "Priya Patel", "Emma Svensson",
         "Karl Andersson", "Sofia Martinez", "David Cohen", "Linda Berg", "Oscar Wilde", "Fatima Hussain", "Ingrid Larsen", "Thomas Müller",
         "Elena Popescu", "Yuki Sato", "Min Jun Park", "Aisha Khan", "Pierre Lefevre", "Marco Bianchi", "Olga Ivanova", "Tariq Mansour",
         "Chloe Nguyen", "Liam O'Connor", "Noah Williams", "Ava Johnson", "Hiroshi Nakamura", "Mei Ling Wong", "Ahmed Hassan", "Mohammed Ali",
         "Jan Kowalski", "Eva Novak", "Pablo Fernandez", "Isabella Costa", "Klaus Becker", "Freya Olsen", "Gustav Lindgren", "Astrid Holm",
         "Svensson Bygg AB", "Nordic Foods Ltd", "Blue Harbour Shipping AS", "Alpine Software GmbH", "Green Valley Farms LLC", "Sunrise Trading Co", "Oslo Capital Partners AS",
         "Baltic Logistics SIA", "Madrid Consulting SL", "Tokyo Electronics KK"]
for q in CLEAN:
    add("clean_no_match", q, "ALL", "N", "must return no candidate")

OUT.mkdir(parents=True, exist_ok=True)
json.dump({k: {"type": v[0], "names": v[1]} for k, v in E.items()}, open(OUT / "watchlist_names.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
with open(OUT / "name_cases.csv", "w", encoding="utf-8", newline="") as f:
    w = csv.writer(f)
    w.writerow(["id", "category", "query", "entity", "expect", "note"])
    w.writerows(rows)
print(len(rows), "cases,", len(E), "listed entities")
