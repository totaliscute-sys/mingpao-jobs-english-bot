#!/usr/bin/env python3
"""
Local offline test suite for the job-filtering, school-classification,
and block-detection logic.

Runs WITHOUT any network / Telegram / secrets — exercises pure functions
against real job titles and school names observed in production runs.
"""

import os
import tempfile
import mingpao_jobs as m


def classify(title, school="", content=""):
    """Run a job through the same gates classify_jobs() uses, return (accepted, reason)."""
    is_teaching, why = m.is_teaching_role(title, content)
    if not is_teaching:
        return False, f"non-teaching ({why})"

    is_support, kw = m.is_support_role(title)
    if is_support:
        return False, f"support/TA ({kw})"

    is_sub, _ = m.is_substitute_role(title)
    if is_sub:
        return False, "substitute"

    if not m.is_confirmed_primary_school(school, content, title):
        return False, "not-primary"

    if m.is_social_service_org(school) and school:
        return False, "social-service"

    is_eng, eng_why = m.is_english_subject(title, content)
    if not is_eng:
        return False, f"not-english ({eng_why})"

    return True, eng_why


# (title, school, content, expected_accept)
CLASSIFY_CASES = [
    # --- should be ACCEPTED: APSM / PSM / degree English-subject primary posts ---
    ("助理小學學位教師 (英文科) (2026/27 學年)", "官立小學", "", True),
    ("常額助理小學學位教師 (英文科) (2026/2027 年度)", "天主教小學", "", True),
    ("合約英語教師 (APSM) (2026年9月到任)", "保良局某小學", "", True),
    ("英文科主任 / 小學學位教師 (PSM)", "津貼小學", "", True),
    ("Teacher of English", "ST. PAUL'S COLLEGE PRIMARY SCHOOL 聖保羅書院小學", "", True),
    ("英文科教師 (小學部)", "香港浸會大學附屬學校王錦輝中小學", "", True),
    ("英文科教師", "高主教書院小學部 RAIMONDI COLLEGE PRIMARY SECTION", "", True),
    ("助理小學學位教師 APSM (2026/27)", "聖博德天主教小學",
     "本校為一所津貼小學，現誠聘助理小學學位教師一名，任教英文科，"
     "須具備認可大學學位及小學師資訓練，並通過《基本法及香港國安法》測試。"
     "申請人須負責課堂教學、評估學生及班主任工作。有意者請將履歷電郵至本校。" * 2, True),
    ("常額/合約助理小學學位教師(中/英/數)或特殊教育支援老師(SENST)", "某小學",
     "本校為一所津貼小學，現誠聘助理小學學位教師，任教英文科，須具備認可大學學位及師資訓練。" * 3, True),

    # --- should be REJECTED: teaching assistant / support / tutor roles ---
    ("支援教師 / 教學助理 (9 月到職)", "某小學",
     "Applicants should have a good command of written and spoken English.", False),
    ("教學助理 TA", "某小學", "", False),
    ("English Language Associate Teacher", "某小學", "", False),
    ("英文科教學助理", "某小學", "", False),
    ("教師助理 (英文科)", "某小學", "", False),
    ("合約中文/英文科教師助理", "某小學", "", False),
    ("合約課室助理 (英文科)", "某小學", "協助英文科教師處理課堂及教學工作。", False),
    ("Full-time English Teaching Assistant (NT)", "某小學", "Work closely with English teachers.", False),
    ("English Language Teaching Assistant (ELTA) (2026-27)", "某小學", "Assist English teachers in lessons.", False),
    ("English Activity Tutor (Part-time)", "某小學", "Collaborate with school teachers.", False),
    ("Director of English Musical (2026-27)", "某小學", "Lead musical rehearsal with teachers.", False),

    # --- should be REJECTED: NET / 外籍 (all hyphenations & word orders) ---
    ("Full-time Native-speaking English Teacher", "某小學", "", False),
    ("Native-English-speaking Teacher (Part-time)", "某小學", "", False),
    ("Substitute Teacher (NET) (Maternity Leave)", "某小學", "", False),
    ("外籍英語教師 (小學部)", "某小學", "", False),

    # --- should be REJECTED: MOI false positives (non-English subject taught in English) ---
    ("Full-Time Contract Teacher for PE in English", "某小學", "", False),
    ("Full-Time Teaching (PE / Mathematics in English)", "某小學", "Seeking a qualified teacher.", False),
    ("Teacher - Mathematics using English as the MOI (2026-2027)", "某小學", "", False),
    ("Teacher - Mathematics, Science and STEAM using English as the MOI", "某小學", "", False),
    ("Subject Teachers (taught in English)", "某小學", "", False),

    # --- should be REJECTED: substitute / 代課 ---
    ("日薪代課教師 (地理科) (2026-2027 學年)", "某小學", "", False),
    ("Supply English Teacher", "某小學", "", False),
    ("Relief English Teacher (Primary)", "某小學", "", False),

    # --- should be REJECTED: wrong subject ---
    ("中文科教師 (合約) 一名", "某小學", "", False),
    ("數學科合約教師", "某小學", "", False),
    ("香港課程小學教師 - 數學、英國語文、視覺藝術", "某小學", "", False),
    ("Specialised IT Teacher (2026-2027)", "某小學", "", False),

    # --- should be REJECTED: secondary / DSE / through-train Sec Section ---
    ("英文科教師", "某中學", "", False),
    ("English Graduate Teacher (Sec. Section) (2026-27)", "某中小學 Secondary & Primary School", "", False),
    ("英文科教師 - 中四至中六 DSE", "香港浸會大學附屬學校王錦輝中小學", "設有小學部及中學部" * 20, False),
    ("英文科老師 (DSE 課程部)", "石門國際課程中心", "", False),

    # --- should be REJECTED: Mainland schools & tutorial centers ---
    ("英文科教師 (小學部)", "佛山暨大港澳子弟學校", "", False),
    ("英文科教師", "深圳市福田區益田花園學校", "小學英文科" * 20, False),
    ("英文科教師", "香港普通話研習社科技創意小學", "", True),  # Real HK primary school!

    # --- generic teacher whose content only *requires* English -> NOT english ---
    ("助理小學學位教師 (2026/27)", "某小學",
     "Requirements: degree holder with good command of English and Chinese.", False),
]

SCHOOL_INFO_CASES = [
    ("TIN SHUI WAI CATHOLIC PRIMARY SCHOOL 天水圍天主教小學", "津貼小學", "元朗區"),
    ("MA ON SHAN LING LIANG PRIMARY SCHOOL 馬鞍山靈糧小學", "津貼小學", "沙田區"),
    ("PRECIOUS BLOOD PRIMARY SCHOOL ( WAH FU ESTATE ) 華富邨寶血小學", "津貼小學", "南區"),
    ("PRECIOUS BLOOD PRIMARY SCHOOL 寶血小學", "津貼小學", "灣仔區"),
    ("ST. PAUL'S COLLEGE PRIMARY SCHOOL 聖保羅書院小學", "直資小學", "南區"),
    ("PO LEUNG KUK CAMOES TAN SIU LIN PRIMARY SCHOOL 保良局陳守仁小學", "直資小學", "油尖旺區"),
    ("DIOCESAN GIRLS' JUNIOR SCHOOL 拔萃女小學", "私立小學", "油尖旺區"),
    ("ST. FRANCIS OF ASSISI'S ENGLISH PRIMARY SCHOOL 聖方濟各英文小學", "私立小學", "深水埗區"),
    ("CCC WANCHAI CHURCH KEI TO PRIMARY SCHOOL 中華基督教會灣仔堂基道小學", "津貼小學", "九龍城區"),
    ("SKH ST PETER'S PRIMARY SCHOOL 聖公會聖彼得小學", "津貼小學", "中西區"),
    ("ST. PETER'S CATHOLIC PRIMARY SCHOOL 聖伯多祿天主教小學", "津貼小學", "南區"),
    ("官立嘉道理爵士小學", "官立小學", "未知地區"),
]


def run_classify_tests():
    passed = failed = 0
    print("=== 1. Job Classification Tests ===")
    for title, school, content, expected in CLASSIFY_CASES:
        accepted, reason = classify(title, school, content)
        ok = accepted == expected
        mark = "✓" if ok else "✗ FAIL"
        verdict = "ACCEPT" if accepted else "reject"
        print(f"{mark}  [{verdict:6}] {title[:44]:44}  ({reason})")
        if ok:
            passed += 1
        else:
            failed += 1
            print(f"        expected {'ACCEPT' if expected else 'reject'} | school={school}")
    return passed, failed


def run_school_info_tests():
    passed = failed = 0
    print("\n=== 2. School Type & District Tests ===")
    orig_tavily = os.environ.pop("TAVILY_API_KEY", None)
    try:
        for school, exp_type, exp_dist in SCHOOL_INFO_CASES:
            info = m.infer_school_info_from_name(school)
            ok = info["type_chinese"] == exp_type and info["district"] == exp_dist
            mark = "✓" if ok else "✗ FAIL"
            print(f"{mark}  {school[:36]:36} -> {info['type_chinese']} / {info['district']}")
            if ok:
                passed += 1
            else:
                failed += 1
                print(f"        expected {exp_type} / {exp_dist}")
    finally:
        if orig_tavily is not None:
            os.environ["TAVILY_API_KEY"] = orig_tavily
    return passed, failed


def run_block_and_state_tests():
    passed = failed = 0
    print("\n=== 3. Cloudflare Block & State Helper Tests ===")

    checks = [
        (
            "403 Cf-Mitigated challenge",
            m.is_cloudflare_or_forbidden_block(
                403, {"Cf-Mitigated": "challenge"}, "<title>Just a moment...</title>"
            )[0] is True,
        ),
        (
            "403 generic forbidden",
            m.is_cloudflare_or_forbidden_block(403, {}, "Forbidden")[0] is True,
        ),
        (
            "200 OK not blocked",
            m.is_cloudflare_or_forbidden_block(200, {}, "<html>ok</html>")[0] is False,
        ),
        (
            "429 rate-limit is retriable (not 403 block)",
            m.is_cloudflare_or_forbidden_block(429, {}, "Too Many Requests")[0] is False,
        ),
        (
            "title_prescreen rejects MOI PE in English",
            m.title_prescreen({"title": "Full-Time Contract Teacher for PE in English", "school": "某小學"}) is not None,
        ),
        (
            "title_prescreen rejects DSE on through-train school",
            m.title_prescreen({"title": "英文科教師 - 中四至中六 DSE", "school": "王錦輝中小學"}) is not None,
        ),
        (
            "title_prescreen keeps APSM English post",
            m.title_prescreen({"title": "助理小學學位教師 (英文科)", "school": "聖博德天主教小學"}) is None,
        ),
    ]

    # Test save_sent_jobs preserves order and deduplicates
    orig_file = m.SENT_JOBS_FILE
    try:
        with tempfile.TemporaryDirectory() as tmp:
            m.SENT_JOBS_FILE = os.path.join(tmp, "sent.json")
            m.save_sent_jobs(["u2", "u1", "u2", "u3"])
            loaded = m.load_sent_jobs_list()
            checks.append(("save_sent_jobs preserves order & deduplicates", loaded == ["u2", "u1", "u3"]))
    finally:
        m.SENT_JOBS_FILE = orig_file

    for name, ok in checks:
        mark = "✓" if ok else "✗ FAIL"
        print(f"{mark}  {name}")
        if ok:
            passed += 1
        else:
            failed += 1

    return passed, failed


def main():
    p1, f1 = run_classify_tests()
    p2, f2 = run_school_info_tests()
    p3, f3 = run_block_and_state_tests()
    total_passed = p1 + p2 + p3
    total_failed = f1 + f2 + f3
    print("-" * 72)
    print(f"Total: {total_passed} passed, {total_failed} failed")
    raise SystemExit(1 if total_failed else 0)


if __name__ == "__main__":
    main()
