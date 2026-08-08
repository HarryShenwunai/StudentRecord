"""Smoke tests for Flask web routes (no browser automation)."""

from __future__ import annotations

import io
import os
import re

import pytest

from auth.service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME
from web_app import create_app


@pytest.fixture
def client(tmp_path):
    data_file = str(tmp_path / "web_data.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        login = c.post(
            "/login",
            data={
                "username": DEFAULT_ADMIN_USERNAME,
                "password": DEFAULT_ADMIN_PASSWORD,
            },
            follow_redirects=True,
        )
        assert login.status_code == 200
        yield c
    if os.path.exists(data_file):
        try:
            os.remove(data_file)
        except OSError:
            pass


def test_index_ok(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "你好".encode("utf-8") in resp.data
    assert "乐学 Joy".encode("utf-8") in resp.data
    assert "教师工作台".encode("utf-8") not in resp.data


def test_landing_when_logged_out(tmp_path):
    data_file = str(tmp_path / "web_data.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        resp = c.get("/")
        assert resp.status_code == 200
        html = resp.data.decode("utf-8")
        assert "每一次作答" in html and "都值得被看见" in html
        assert "<em>都值得被看见。</em>" in html
        assert "我是家长" in html
        assert "我是教师" in html
        assert 'href="/login?audience=parent"' in html
        assert 'href="/login?audience=teacher"' in html
        assert "登录" in html
        assert "site-header-guest" in html
        assert "record-sheet" in html
        assert "landing-eyebrow" not in html
        assert "landing-mesh" in html
        assert "landing-brand-stage" in html
        assert "brand-mark-ground" in html
        assert "brand-mark-lift" in html
        assert "brand-mark--hero" in html
        assert "如何记" in html
        assert "完整覆盖 Record 教学跟进工作流" in html
        for label in ("作业记录", "知识缺漏", "近期变化", "沟通建议"):
            assert label in html
        assert html.count('role="tab"') >= 4
        assert 'role="tabpanel"' in html
        assert 'aria-selected="true"' in html
        assert 'aria-live="polite"' in html
        assert "教师记录" in html and "家长看到" in html
        assert "证据不足不等于薄弱" in html
        assert "建议由教师确认" in html
        assert "data-theme-switch" in html
        assert 'data-theme-set="light"' in html
        assert 'data-theme-set="dark"' in html
        assert "浅色" in html and "深色" in html
        assert "中文" in html and "English" in html
        assert "data-mobile-nav" not in html
        assert "data-landing-hero" in html
        assert "data-landing-sheet" in html
        assert "data-landing-caps" in html
        assert 'data-cap="homework"' in html
        assert 'data-cap="defect"' in html
        assert 'data-cap="history"' in html
        assert 'data-cap="summary"' in html
        assert 'data-sheet-cap="view"' in html
        assert "data-magnetic" not in html
        assert "data-sheet-replay-btn" in html
        assert "data-landing-artifact" in html
        assert "data-hero-spotlight" in html
        assert 'data-parallax="mesh"' in html
        assert 'data-parallax="mark"' in html
        assert "data-fluid-surface" in html
        assert "data-fluid-displacement" in html
        assert "data-fluid-turbulence" in html
        assert "data-scroll-stack" in html
        assert html.count("data-stack-card") == 4
        # Landing main ink-through-water backdrop (not home ink-well)
        assert "data-landing-ink" in html
        assert "landing-ink-canvas" in html
        assert "ink_fluid.js" in html
        assert "landing-static-cinema" in html
        assert "data-ink-well" not in html
        # Four stack cards map 1:1 onto the four-step capability nav
        assert "做复盘" in html and "定方向" in html
        assert "梳理错题根源" in html and "沉淀阶段学习成果" in html
        assert "data-stack-meter" in html
        assert "data-mobius-orbit" not in html
        assert "data-scroll-reveal" in html
        assert "<em>都值得被看见。</em>" in html
        # Archive-cinema direction: contract first, modular evidence, no eyebrow.
        body = html.split("<body", 1)[1].split(">", 1)[1].lstrip()
        assert body.startswith("<!--\nTHESIS:")
        for contract_key in ("OWN-WORLD:", "STORY:", "FIRST VIEWPORT:", "FORM:", "FINISH:"):
            assert contract_key in body[:1200]
        assert "JOY-CINEMA-ARCHIVE-20260808" in body[:1200]
        assert (
            "unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, and DESIGN.md"
            in body[:1200]
        )
        assert html.count("landing-feature-pane") >= 6
        assert "landing-feature-grid" in html
        assert "一份档案，六个可核对的观察窗" in html
        assert "原始作答留痕" in html
        assert "经典统计继续保留" in html
        assert "landing-contract-console" in html
        assert "不是开发者 API，也不是黑盒评分" in html
        assert "只读查看已关联孩子" in html
        hero_html = html.split('<section class="landing-hero"', 1)[1].split("</section>", 1)[0]
        assert hero_html.count("landing-parent-cta") == 1
        assert hero_html.count("landing-teacher-entry") == 1
        assert "landing-role-entry" not in hero_html
        assert "查看孩子的学习" in hero_html
        assert "教师入口" in hero_html
        guest_header = html.split('<header class="site-header site-header-guest"', 1)[1].split("</header>", 1)[0]
        assert 'audience=parent' not in guest_header
        assert 'audience=teacher' not in guest_header
        assert "landing-parent-cta" not in guest_header
        assert "landing-trust" in html
        assert "landing-trust-list" in html
        assert html.index("landing-trust") < html.index("landing-capabilities")
        assert "landing-faq" in html
        assert "landing-faq-item" in html
        assert html.count("landing-faq-item") >= 4
        assert "is-drawn" not in html
        assert "常见问题" in html
        assert "为学校场景而设计" in html
        assert "仅关联已绑定孩子" in html
        # Persuade paper-field backdrop (logged-out only)
        assert 'class="paper-field"' in html or "paper-field" in html
        assert "data-paper-field" in html
        assert "paper-field__wash" in html
        assert "paper-field__light" in html
        assert "paper-field__rule" in html
        assert "paper-field__grain" in html
        assert 'data-field-intensity="quiet"' not in html
        # Key / parent policy lives on register, not hero.
        register = c.get("/register")
        assert register.status_code == 200
        reg_html = register.data.decode("utf-8")
        assert "通行 Key" in reg_html
        assert "家长" in reg_html
        assert "data-paper-field" in reg_html
        assert 'data-field-intensity="quiet"' in reg_html
        assert "paper-field__wash" in reg_html
        assert "paper-field__light" in reg_html
        assert "paper-field__rule" in reg_html
        assert "paper-field__grain" in reg_html
        login = c.get("/login")
        assert login.status_code == 200
        login_html = login.data.decode("utf-8")
        assert "data-paper-field" in login_html
        assert 'data-field-intensity="quiet"' in login_html
        assert "paper-field__wash" in login_html
        assert "paper-field__light" in login_html
        assert "paper-field__rule" in login_html
        assert "paper-field__grain" in login_html
        assert 'href="/register"' in login_html


def test_login_audience_tabs_and_context_are_preserved(tmp_path):
    app = create_app(
        data_path=str(tmp_path / "audience_web.json"), database_url="memory://"
    )
    app.config["TESTING"] = True
    with app.test_client() as c:
        parent = c.get("/login?audience=parent")
        assert parent.status_code == 200
        html = parent.data.decode("utf-8")
        assert 'role="tablist"' in html
        assert 'id="login-tab-parent"' in html
        assert 'id="login-tab-teacher"' in html
        assert 'aria-controls="login-panel-parent"' in html
        assert 'aria-controls="login-panel-teacher"' in html
        assert 'id="login-panel-parent"' in html
        assert 'id="login-panel-teacher"' in html
        assert html.count('role="tabpanel"') == 2
        assert 'name="audience" value="parent"' in html
        assert "家长账号由管理员开通" in html
        assert 'href="/register"' not in html

        teacher = c.get("/login?audience=teacher")
        teacher_html = teacher.data.decode("utf-8")
        assert 'aria-selected="true"' in teacher_html
        assert 'name="audience" value="teacher"' in teacher_html
        assert "通行 Key" in teacher_html
        assert 'href="/register"' in teacher_html

        neutral = c.get("/login")
        neutral_html = neutral.data.decode("utf-8")
        assert 'name="audience" value="all"' in neutral_html
        assert 'class="auth-audience-all"' in neutral_html

        invalid = c.get("/login?audience=bogus")
        assert 'name="audience" value="all"' in invalid.data.decode("utf-8")

        failed = c.post(
            "/login",
            data={
                "username": "missing@example.com",
                "password": "Missing12",
                "audience": "parent",
            },
        )
        failed_html = failed.data.decode("utf-8")
        assert failed.status_code == 200
        assert 'name="audience" value="parent"' in failed_html
        assert 'aria-live="polite"' in failed_html


def test_home_stays_flat_no_marketing_hero(client):
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "home-orient" in html
    assert "home-links" in html
    assert "home-masthead" in html
    assert "landing-mesh" not in html
    assert "landing-brand-stage" not in html
    assert "brand-mark-ground" not in html
    assert "brand-mark-lift" not in html
    assert "brand-mark--hero" not in html
    assert "landing-cta" not in html
    assert "landing-capabilities" not in html
    assert "record-sheet" not in html
    assert "开始使用" not in html
    assert "注册账号" not in html
    assert "paper-field" not in html
    assert "data-paper-field" not in html
    # Home must not mount landing marketing / ink hooks
    assert "data-landing-hero" not in html
    assert "data-landing-sheet" not in html
    assert "data-landing-caps" not in html
    assert "data-landing-ink" not in html
    assert "data-ink-well" not in html
    assert "ink_fluid.js" not in html
    assert "data-magnetic" not in html
    assert "data-sheet-replay-btn" not in html
    assert "data-landing-artifact" not in html
    assert "data-parallax" not in html
    assert "data-fluid-surface" not in html
    assert "data-scroll-stack" not in html
    assert "data-mobius-orbit" not in html
    assert "data-cap=" not in html
    assert "reading-progress" not in html
    assert "ink-bridge" in html
    assert "ink-bridge--quiet" in html
    assert "home-today" in html
    # Landing marketing sections stay off Home
    assert "landing-trust" not in html
    assert "landing-faq" not in html
    assert "is-drawn" not in html


def test_home_metrics_and_stagger(client):
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "home-masthead" in html
    assert "data-landing-ink" not in html
    assert "data-ink-well" not in html
    assert "ink_fluid.js" not in html
    assert "paper-field" not in html
    assert "data-fluid-surface" not in html
    assert "data-count-to" not in html
    assert "fluent-stack" not in html
    # Empty seed: metrics strip withheld; empty-state CTA instead of zeros
    assert "home-metrics-empty" in html
    assert 'data-empty="system"' in html
    assert 'data-domain="record"' in html
    assert "--row-i" in html
    assert "--group-delay" in html

    client.post("/logout", follow_redirects=True)
    landing = client.get("/")
    landing_html = landing.data.decode("utf-8")
    assert "data-landing-ink" in landing_html
    assert "landing-ink-canvas" in landing_html
    assert "ink_fluid.js" in landing_html
    login = client.get("/login")
    assert login.status_code == 200
    assert "data-landing-ink" not in login.data.decode("utf-8")
    assert "ink_fluid.js" not in login.data.decode("utf-8")


def test_home_metrics_with_real_counts(client):
    client.post(
        "/students",
        data={"action": "add", "stu_id": "H1", "name": "指标生", "comment": ""},
        follow_redirects=True,
    )
    client.post(
        "/homework",
        data={
            "stu_id": "H1",
            "date": "2026-08-01",
            "content": "测",
            "module_name": "模块H1",
            "accuracy": "0.9",
            "performance": "",
        },
        follow_redirects=True,
    )
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "home-metrics" in html
    assert "home-metric-value" in html
    assert "home-metrics-empty" not in html
    assert "home-entry-count" in html
    assert "paper-field" not in html
    assert "data-count-to" not in html


def test_home_card_groups_when_logged_in(client):
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "记录" in html
    assert "查看" in html
    assert "管理" in html
    assert "策略参考" in html
    assert "登出" in html
    assert "知识点目录" in html
    assert 'href="/knowledge-points"' in html
    assert "home-links" in html
    assert "fluent-stack" not in html
    assert "data-count-to" not in html
    assert "no-store" in resp.headers.get("Cache-Control", "")
    assert "中文" in html and "English" in html


def test_logout_clears_session_and_requires_login(client):
    resp = client.post("/logout", follow_redirects=True)
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "已登出" in html
    assert "我是家长" in html and "我是教师" in html
    assert "data-mobile-nav" not in html
    assert "user-bar-logout" not in html
    guarded = client.get("/students", follow_redirects=False)
    assert guarded.status_code in (302, 303)
    assert "/login" in guarded.headers.get("Location", "")


def test_students_pages_ok(client):
    assert client.get("/students").status_code == 200
    assert client.get("/homework").status_code == 200
    assert client.get("/defects").status_code == 200
    assert client.get("/knowledge-points").status_code == 200
    assert client.get("/history").status_code == 200
    assert client.get("/summary").status_code == 200


def test_add_student_and_list(client):
    resp = client.post(
        "/students",
        data={"action": "add", "stu_id": "S100", "name": "测试生", "comment": "备注"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "已新增学生".encode("utf-8") in resp.data
    assert "测试生".encode("utf-8") in resp.data
    assert "S100".encode("utf-8") in resp.data


def test_add_homework_via_web(client):
    client.post(
        "/students",
        data={"action": "add", "stu_id": "S200", "name": "作业生", "comment": ""},
        follow_redirects=True,
    )
    resp = client.post(
        "/homework",
        data={
            "stu_id": "S200",
            "date": "2026-07-01",
            "content": "分数练习",
            "module_name": "分数加减",
            "accuracy": "0.85",
            "performance": "良好",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "已录入作业记录".encode("utf-8") in resp.data

    page = client.get("/homework")
    assert page.status_code == 200
    assert b'name="module_name"' in page.data
    assert b'list="knowledge-point-options"' in page.data or b"knowledge-point-options" in page.data
    assert "分数加减".encode("utf-8") in page.data


def test_add_defect_progress_chinese(client):
    client.post(
        "/students",
        data={"action": "add", "stu_id": "S300", "name": "缺漏生", "comment": ""},
        follow_redirects=True,
    )
    resp = client.post(
        "/defects",
        data={
            "action": "add_defect",
            "stu_id": "S300",
            "module_name": "分数除法",
            "reason": "概念不清",
            "freq": "2",
            "suggestion": "多练",
            "progress": "Improving",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "已记录知识缺漏".encode("utf-8") in resp.data
    assert "分数除法".encode("utf-8") in resp.data

    hist = client.get("/history?name=缺漏生")
    assert hist.status_code == 200
    assert "分数除法".encode("utf-8") in hist.data
    assert "改进中".encode("utf-8") in hist.data


def test_add_knowledge_point_via_web(client):
    import re

    resp = client.post(
        "/knowledge-points",
        data={
            "action": "add_knowledge_point",
            "kp_name": "小学(加减)",
            "kp_category": "",
            "kp_note": "父层",
            "kp_parent_id": "",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "已新建知识点".encode("utf-8") in resp.data
    assert "小学(加减)".encode("utf-8") in resp.data

    page = client.get("/knowledge-points")
    assert "小学(加减)".encode("utf-8") in page.data
    assert b'name="kp_parent_id"' in page.data
    defects_page = client.get("/defects")
    assert b'name="kp_parent_id"' not in defects_page.data
    assert "知识点 / 模块目录".encode("utf-8") not in defects_page.data

    html = page.data.decode("utf-8")
    match = re.search(
        r'<option value="(KP[^"]+)"[^>]*>\s*小学\(加减\)\s*</option>',
        html,
    )
    assert match, "parent option not found in knowledge catalog"
    parent_id = match.group(1)

    child = client.post(
        "/knowledge-points",
        data={
            "action": "add_knowledge_point",
            "kp_name": "加减(G1)",
            "kp_parent_id": parent_id,
            "kp_note": "",
            "kp_category": "",
        },
        follow_redirects=True,
    )
    assert child.status_code == 200
    assert "加减(G1)".encode("utf-8") in child.data
    assert "小学(加减) / 加减(G1)".encode("utf-8") in child.data

    searched = client.get("/knowledge-points?kp_q=加减")
    assert searched.status_code == 200
    body = searched.data.decode("utf-8")
    assert "小学(加减)" in body
    assert "加减(G1)" in body


def test_knowledge_page_en_i18n(client):
    """Knowledge catalog EN chrome comes from knowledge.* keys, not defects.*."""
    client.post(
        "/knowledge-points",
        data={
            "action": "add_knowledge_point",
            "kp_name": "EN Topic",
            "kp_category": "",
            "kp_note": "",
            "kp_parent_id": "",
        },
        follow_redirects=True,
    )
    client.get("/lang/en")
    page = client.get("/knowledge-points")
    assert page.status_code == 200
    html = page.data.decode("utf-8")
    assert "Topic / module catalog" in html
    assert "Hierarchy path" in html
    assert "Create topic" in html
    assert "Filter catalog" in html
    assert "Supports parent/child topics" in html
    assert "Actions" in html
    assert "Edit" in html
    assert "Delete" in html
    # Must not still render via deprecated defects.catalog_hint Chinese copy.
    assert "支持父子层级" not in html
    assert "知识点 / 模块目录" not in html
    client.get("/lang/zh")


def test_defects_edit_kp_redirects_to_knowledge_points(client):
    client.post(
        "/knowledge-points",
        data={
            "action": "add_knowledge_point",
            "kp_name": "旧链知识点",
            "kp_category": "",
            "kp_note": "",
            "kp_parent_id": "",
        },
        follow_redirects=True,
    )
    page = client.get("/knowledge-points")
    match = re.search(
        r'<option value="(KP[^"]+)"[^>]*>\s*旧链知识点\s*</option>',
        page.data.decode("utf-8"),
    )
    assert match, "knowledge point id not found"
    kp_id = match.group(1)

    resp = client.get("/defects?edit_kp={0}".format(kp_id), follow_redirects=False)
    assert resp.status_code == 302
    loc = resp.headers.get("Location") or ""
    assert "/knowledge-points" in loc
    assert "edit_kp={0}".format(kp_id) in loc

    # Without edit_kp, /defects stays on the gaps page.
    plain = client.get("/defects", follow_redirects=False)
    assert plain.status_code == 200


def test_knowledge_write_only_cannot_access_defects(tmp_path):
    data_file = str(tmp_path / "kp_only_perm.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        svc = app.config["AUTH_SERVICE"]
        ok, _, msg = svc.create_user(
            "kp_only",
            "Teacher12",
            "teacher",
            permissions=["knowledge.write"],
        )
        assert ok, msg
        login = c.post(
            "/login",
            data={"username": "kp_only", "password": "Teacher12"},
            follow_redirects=True,
        )
        assert login.status_code == 200

        catalog = c.get("/knowledge-points")
        assert catalog.status_code == 200
        assert "知识点 / 模块目录".encode("utf-8") in catalog.data

        denied = c.get("/defects", follow_redirects=False)
        assert denied.status_code in (302, 303)
        denied_follow = c.get("/defects", follow_redirects=True)
        assert "权限不足".encode("utf-8") in denied_follow.data
        assert "<h1>知识缺漏</h1>".encode("utf-8") not in denied_follow.data


def test_defects_write_only_cannot_create_knowledge_point(tmp_path):
    data_file = str(tmp_path / "defect_only_perm.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        svc = app.config["AUTH_SERVICE"]
        ok, _, msg = svc.create_user(
            "def_only",
            "Teacher12",
            "teacher",
            permissions=["defects.write"],
        )
        assert ok, msg
        login = c.post(
            "/login",
            data={"username": "def_only", "password": "Teacher12"},
            follow_redirects=True,
        )
        assert login.status_code == 200

        gaps = c.get("/defects")
        assert gaps.status_code == 200
        assert "<h1>知识缺漏</h1>".encode("utf-8") in gaps.data

        blocked = c.get("/knowledge-points", follow_redirects=False)
        assert blocked.status_code in (302, 303)

        create_denied = c.post(
            "/knowledge-points",
            data={
                "action": "add_knowledge_point",
                "kp_name": "越权知识点",
                "kp_category": "",
                "kp_note": "",
                "kp_parent_id": "",
            },
            follow_redirects=True,
        )
        assert create_denied.status_code == 200
        assert "权限不足".encode("utf-8") in create_denied.data
        assert "已新建知识点".encode("utf-8") not in create_denied.data
        assert "<h1>知识点 / 模块目录</h1>".encode("utf-8") not in create_denied.data


def test_validation_empty_student_id(client):
    resp = client.post(
        "/students",
        data={"action": "add", "stu_id": "", "name": "无名", "comment": ""},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "学号不能为空".encode("utf-8") in resp.data


def test_summary_route(client):
    client.post(
        "/students",
        data={"action": "add", "stu_id": "S400", "name": "总结生", "comment": ""},
        follow_redirects=True,
    )
    client.post(
        "/homework",
        data={
            "stu_id": "S400",
            "date": "2026-07-10",
            "content": "测验",
            "module_name": "单元测验",
            "accuracy": "0.5",
            "performance": "",
        },
        follow_redirects=True,
    )
    resp = client.get("/summary?name=总结生")
    assert resp.status_code == 200
    assert "平均正确率".encode("utf-8") in resp.data
    assert "总结生".encode("utf-8") in resp.data
    assert "正确率趋势".encode("utf-8") in resp.data


def test_add_homework_fraction_via_web(client):
    client.post(
        "/students",
        data={"action": "add", "stu_id": "S201", "name": "分数生", "comment": ""},
        follow_redirects=True,
    )
    resp = client.post(
        "/homework",
        data={
            "stu_id": "S201",
            "date": "2026-07-02",
            "content": "分数正确率",
            "module_name": "分数",
            "accuracy": "3/4",
            "performance": "",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "已录入作业记录".encode("utf-8") in resp.data


def test_batch_import_and_trend_routes(client):
    assert client.get("/students/import").status_code == 200
    # /trend redirects to unified /summary
    trend_redirect = client.get("/trend")
    assert trend_redirect.status_code == 302
    assert "/summary" in (trend_redirect.headers.get("Location") or "")

    resp = client.post(
        "/students/import",
        data={"import_text": "S500,导入生,批注\nS501,另一人\n"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "成功导入".encode("utf-8") in resp.data

    client.post(
        "/homework",
        data={
            "stu_id": "S500",
            "date": "2026-07-01",
            "content": "A",
            "module_name": "模块A",
            "accuracy": "1/2",
            "performance": "",
        },
        follow_redirects=True,
    )
    client.post(
        "/homework",
        data={
            "stu_id": "S500",
            "date": "2026-07-02",
            "content": "B",
            "module_name": "模块B",
            "accuracy": "0.8",
            "performance": "",
        },
        follow_redirects=True,
    )
    redirected = client.get("/trend?name=导入生&n=3")
    assert redirected.status_code == 302
    loc = redirected.headers.get("Location") or ""
    assert "/summary" in loc
    assert "name=" in loc

    summary = client.get("/summary?name=导入生&n=3")
    assert summary.status_code == 200
    assert "上升".encode("utf-8") in summary.data or "正确率".encode("utf-8") in summary.data
    assert "正确率趋势".encode("utf-8") in summary.data


def test_summary_export_download(client):
    client.post(
        "/students",
        data={"action": "add", "stu_id": "S600", "name": "导出生", "comment": ""},
        follow_redirects=True,
    )
    client.post(
        "/homework",
        data={
            "stu_id": "S600",
            "date": "2026-07-01",
            "content": "测验",
            "module_name": "导出模块",
            "accuracy": "0.7",
            "performance": "",
        },
        follow_redirects=True,
    )
    resp = client.get("/summary/export?name=导出生&fmt=txt")
    assert resp.status_code == 200
    assert "text/plain" in (resp.content_type or "")
    assert "导出生".encode("utf-8") in resp.data

    resp_csv = client.get("/summary/export?name=导出生&fmt=csv")
    assert resp_csv.status_code == 200
    assert "text/csv" in (resp_csv.content_type or "")
    assert b"S600" in resp_csv.data


def _register_teacher(client, email: str, display_name: str, password: str = "Teacher12"):
    from auth.teacher_key import current_code

    resp = client.post(
        "/register",
        data={
            "email": email,
            "display_name": display_name,
            "password": password,
            "confirm_password": password,
            "access_key": current_code(),
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "你好".encode("utf-8") in resp.data
    return resp


def _login_teacher(client, email: str, password: str = "Teacher12"):
    resp = client.post(
        "/login",
        data={
            "username": email,
            "password": password,
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    return resp


def _grant_students_edit(app, email: str):
    auth = app.config["AUTH_SERVICE"]
    user = auth.backend.get_user_by_email(email)
    assert user is not None
    perms = list(user.permissions)
    if "students.edit" not in perms:
        perms.append("students.edit")
    auth.backend.update_user(user.id, permissions=perms)
    return auth.backend.get_user_by_id(user.id)


def test_student_owner_teacher_can_edit_other_cannot(tmp_path):
    data_file = str(tmp_path / "owner_web.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        _register_teacher(c, "ta@school.com", "教师甲")
        c.post("/students", data={
            "action": "add", "stu_id": "SO1", "name": "甲创建生", "comment": "c1",
        }, follow_redirects=True)
        # Default teacher has students.write but not students.edit
        page = c.get("/students")
        assert "甲创建生".encode("utf-8") in page.data
        assert b"edit=SO1" not in page.data
        blocked = c.post(
            "/students",
            data={"action": "edit", "stu_id": "SO1", "name": "应失败", "comment": ""},
            follow_redirects=True,
        )
        assert "权限不足：无法编辑学生".encode("utf-8") in blocked.data
        c.get("/logout")

        _register_teacher(c, "tb@school.com", "教师乙")
        _grant_students_edit(app, "tb@school.com")
        listed = c.get("/students")
        assert "甲创建生".encode("utf-8") in listed.data
        # Has students.edit but is not owner
        assert b"edit=SO1" not in listed.data
        denied = c.post(
            "/students",
            data={"action": "edit", "stu_id": "SO1", "name": "改名", "comment": ""},
            follow_redirects=True,
        )
        assert "仅创建者或管理员可编辑该学生".encode("utf-8") in denied.data
        del_denied = c.post(
            "/students",
            data={"action": "delete", "stu_id": "SO1"},
            follow_redirects=True,
        )
        assert "仅创建者或管理员可删除该学生".encode("utf-8") in del_denied.data
        still = c.get("/students")
        assert "甲创建生".encode("utf-8") in still.data
        c.get("/logout")

        _login_teacher(c, "ta@school.com")
        _grant_students_edit(app, "ta@school.com")
        page = c.get("/students")
        assert b"edit=SO1" in page.data
        ok_edit = c.post(
            "/students",
            data={"action": "edit", "stu_id": "SO1", "name": "甲改名", "comment": "c2"},
            follow_redirects=True,
        )
        assert "已更新学生".encode("utf-8") in ok_edit.data
        assert "甲改名".encode("utf-8") in ok_edit.data


def test_admin_can_edit_other_teacher_student(tmp_path):
    data_file = str(tmp_path / "admin_owner.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        _register_teacher(c, "tc@school.com", "教师丙")
        c.post("/students", data={
            "action": "add", "stu_id": "SO2", "name": "丙创建生", "comment": "",
        }, follow_redirects=True)
        c.get("/logout")

        login = c.post(
            "/login",
            data={
                "username": DEFAULT_ADMIN_USERNAME,
                "password": DEFAULT_ADMIN_PASSWORD,
            },
            follow_redirects=True,
        )
        assert login.status_code == 200
        resp = c.post(
            "/students",
            data={"action": "edit", "stu_id": "SO2", "name": "管理员改", "comment": ""},
            follow_redirects=True,
        )
        assert "已更新学生".encode("utf-8") in resp.data
        assert "管理员改".encode("utf-8") in resp.data


def test_legacy_unowned_student_editable_by_teacher(tmp_path):
    data_file = str(tmp_path / "legacy_owner.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.app_context():
        data = app.config["APP_DATA"]
        from models import Student
        from utils import now_str

        data.students.append(
            Student(
                id="LEG1",
                name="遗留学生",
                create_time=now_str(),
                comment="",
                created_by="",
            )
        )
        with app.config["DB_BACKEND"].uow_factory() as uow:
            uow.repositories.classic.upsert_student(
                Student(
                    id="LEG1",
                    name="遗留学生",
                    create_time=now_str(),
                    comment="",
                    created_by="",
                )
            )
            uow.commit()
    with app.test_client() as c:
        _register_teacher(c, "td@school.com", "教师丁")
        # Without students.edit, cannot edit legacy student either
        denied = c.post(
            "/students",
            data={"action": "edit", "stu_id": "LEG1", "name": "应失败", "comment": ""},
            follow_redirects=True,
        )
        assert "权限不足：无法编辑学生".encode("utf-8") in denied.data
        _grant_students_edit(app, "td@school.com")
        resp = c.post(
            "/students",
            data={"action": "edit", "stu_id": "LEG1", "name": "遗留已改", "comment": ""},
            follow_redirects=True,
        )
        assert "已更新学生".encode("utf-8") in resp.data
        assert "遗留已改".encode("utf-8") in resp.data


def test_import_sets_created_by_owner(tmp_path):
    data_file = str(tmp_path / "import_owner.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        _register_teacher(c, "te@school.com", "教师戊")
        resp = c.post(
            "/students/import",
            data={"import_text": "IMP1,导入生\n"},
            follow_redirects=True,
        )
        assert resp.status_code == 200
        assert "导入生".encode("utf-8") in resp.data
        students = app.config["APP_DATA"].students
        imported = next(s for s in students if s.id == "IMP1")
        assert imported.created_by
        auth = app.config["AUTH_SERVICE"]
        te = auth.backend.get_user_by_email("te@school.com")
        assert te is not None
        assert imported.created_by == te.id
        # Default teacher cannot edit without students.edit
        page = c.get("/students")
        assert b"edit=IMP1" not in page.data
        _grant_students_edit(app, "te@school.com")
        page = c.get("/students")
        assert b"edit=IMP1" in page.data


def test_users_page_lists_students_edit_perm(tmp_path):
    data_file = str(tmp_path / "users_edit_perm.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        login = c.post(
            "/login",
            data={
                "username": DEFAULT_ADMIN_USERNAME,
                "password": DEFAULT_ADMIN_PASSWORD,
            },
            follow_redirects=True,
        )
        assert login.status_code == 200
        resp = c.get("/users")
        assert resp.status_code == 200
        assert "编辑学生档案".encode("utf-8") in resp.data
        assert b"students.edit" in resp.data
        assert "确认".encode("utf-8") in resp.data


def test_sync_page_shows_db_counts_not_server_path(client):
    client.post(
        '/students',
        data={'action': 'add', 'stu_id': 'SYNC1', 'name': '同步生', 'comment': ''},
        follow_redirects=True,
    )
    resp = client.get('/sync')
    assert resp.status_code == 200
    assert '当前数据库业务数据'.encode('utf-8') in resp.data
    assert '下载备份到本机'.encode('utf-8') in resp.data
    assert '从本机选择文件并导入'.encode('utf-8') in resp.data
    assert '你的电脑'.encode('utf-8') in resp.data
    assert 'JSON 路径'.encode('utf-8') not in resp.data
    assert '导出到 JSON'.encode('utf-8') not in resp.data
    assert '学生 1'.encode('utf-8') in resp.data


def test_sync_download_returns_json_backup(client):
    import json

    client.post(
        '/students',
        data={'action': 'add', 'stu_id': 'DL1', 'name': '下载生', 'comment': ''},
        follow_redirects=True,
    )
    resp = client.get('/sync/download')
    assert resp.status_code == 200
    ctype = resp.headers.get('Content-Type', '')
    assert 'application/json' in ctype or 'octet-stream' in ctype
    disposition = resp.headers.get('Content-Disposition', '')
    assert 'attachment' in disposition
    assert 'homework_backup_' in disposition
    payload = json.loads(resp.data.decode('utf-8'))
    assert 'students' in payload
    assert 'homeworks' in payload
    assert 'defects' in payload
    assert 'knowledge_points' in payload
    assert any(s.get('id') == 'DL1' for s in payload['students'])
    assert 'users' not in payload


def test_sync_upload_replaces_business_data(client):
    import json

    client.post(
        '/students',
        data={'action': 'add', 'stu_id': 'OLD1', 'name': '旧学生', 'comment': ''},
        follow_redirects=True,
    )
    backup = {
        'students': [
            {
                'id': 'UP1',
                'name': '上传生',
                'create_time': '2026-01-01 00:00:00',
                'comment': '',
            }
        ],
        'homeworks': [],
        'defects': [],
        'knowledge_points': [],
    }
    raw = json.dumps(backup, ensure_ascii=False).encode('utf-8')
    resp = client.post(
        '/sync',
        data={
            'action': 'upload',
            'backup': (io.BytesIO(raw), 'restore.json'),
        },
        content_type='multipart/form-data',
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert '已从上传文件导入数据库'.encode('utf-8') in resp.data
    listed = client.get('/students')
    assert '上传生'.encode('utf-8') in listed.data
    assert '旧学生'.encode('utf-8') not in listed.data
    me = client.get('/account')
    assert me.status_code == 200


def test_sync_requires_permission(tmp_path):
    data_file = str(tmp_path / 'sync_perm.json')
    app = create_app(data_path=data_file, database_url='memory://')
    app.config['TESTING'] = True
    with app.test_client() as c:
        _register_teacher(c, 'nosync@school.com', '无同步教师')
        for path in ('/sync', '/sync/download'):
            resp = c.get(path, follow_redirects=False)
            assert resp.status_code in (302, 303)
        denied = c.get('/sync', follow_redirects=True)
        assert denied.status_code == 200
        assert '下载备份到本机'.encode('utf-8') not in denied.data
        assert "权限不足".encode("utf-8") in denied.data
        assert b"data.sync" not in denied.data


def test_unified_page_titles_and_footer(client):
    pages = {
        "/students": ("学生", "<h1>学生</h1>"),
        "/homework": ("记作业", "<h1>记作业</h1>"),
        "/history": ("学习情况", "<h1>学习情况</h1>"),
        "/attention": ("年级关注", "<h1>年级关注</h1>"),
    }
    for path, (title_bit, h1) in pages.items():
        resp = client.get(path)
        assert resp.status_code == 200
        html = resp.data.decode("utf-8")
        assert title_bit in html
        assert h1 in html
        assert "乐学 Joy · 作业、缺漏与进步的学习档案，安全保存在本校会话中。" in html
        assert "本地保存" not in html
        assert 'aria-live="polite"' in html
        assert "style.css?v=" in html
        assert "app.js?v=" in html


def test_static_version_matches_css_mtime(client):
    app = client.application
    version = app.config.get("STATIC_VERSION")
    assert version
    style_path = os.path.join(app.static_folder or "", "style.css")
    expected = str(int(os.path.getmtime(style_path)))
    assert version == expected
    home = client.get("/")
    assert ("style.css?v=" + expected).encode("utf-8") in home.data


def test_style_css_design_tokens_and_form_types(client):
    resp = client.get("/static/style.css")
    assert resp.status_code == 200
    css = resp.data.decode("utf-8")
    assert len(css) > 1000
    for token in (
        "--text:",
        "--border:",
        "--panel-bg:",
        "--accent-soft:",
        "--ink:",
        "--gold:",
        "--brand:",
        "--brand-soft:",
        "--brand-hover:",
        "--canvas:",
        "--s-12:",
        "--max: 1080px",
        "#0A2540",
        "#A07D3E",
        "--domain-students:",
        "--domain-homework:",
        "--domain-defects:",
        "--domain-summary:",
        "--domain-admin:",
        "--vermillion:",
        'input[type="password"]',
        'input[type="email"]',
        'input[type="number"]',
        'input[type="url"]',
        ":focus-visible",
        ":disabled",
        "prefers-reduced-motion",
        ".form-grid-spaced",
        ".form-actions-end",
        "@keyframes rise",
        "brand-seal",
        ".record-sheet",
        ".nav-text-link",
        "--touch-min:",
        "--table-head:",
        "--input-bg:",
        ".data-table",
        ".filter-bar",
        ".status-pill",
        ".empty-state",
        ".block-loading",
        ".btn-small",
        '[data-theme="dark"]',
    ):
        assert token in css, token
    assert "background: var(--input-bg)" in css
    # Table headers must use tokens (no light-only slate wash left on th)
    assert "th {" in css
    assert "--table-head" in css
    dark_block = css.split('[data-theme="dark"]', 1)[-1][:2500]
    assert "--table-head:" in dark_block
    assert "--input-bg:" in dark_block


def test_interaction_feedback_layer_and_attention_i18n(client):
    """Shared feedback hooks, attention i18n, unified table classes."""
    home = client.get("/").data.decode("utf-8")
    assert "data-flash-list" in home
    assert 'id="ui-feedback-i18n"' in home
    assert "data-ui-live" in home
    assert "ui.processing" not in home or '"processing"' in home

    js = client.get("/static/app.js").data.decode("utf-8")
    for fn in (
        "initFilterBusy",
        "initDeleteRows",
        "initFlashEnhance",
        "initAnalysisTabs",
        "initConflictRecovery",
        "createStatusPoller",
        "LxFeedback",
        "initDirtyForms",
    ):
        assert fn in js, fn
    assert "main .panel" not in js or "never batch-reveal" in js or "Landing how-steps only" in js

    att = client.get("/attention").data.decode("utf-8")
    assert "全部年级" in att
    assert "筛选" in att
    assert "年级" in att
    assert "option value=\"\">年级</option>" not in att
    assert "filter-bar" in att
    assert "data-results" in att
    assert ">年级</span>" in att or "common.grade" not in att

    students = client.get("/students").data.decode("utf-8")
    assert "filter-bar" in students
    assert "data-results" in students
    assert "empty-state" in students or "data-table" in students
    assert "btn-small" not in students
    assert "workbench-head" in students

    assessments = client.get("/assessments")
    if assessments.status_code == 200:
        ahtml = assessments.data.decode("utf-8")
        assert "btn-small" not in ahtml
        assert "btn-sm" in ahtml or "assessments" in ahtml

    summary = client.get("/summary").data.decode("utf-8")
    assert "filter-bar" in summary
    assert "data-results" in summary

    css = client.get("/static/style.css").data.decode("utf-8")
    assert ".empty-state" in css
    assert "skeleton-shine" in css
    assert "--table-zebra:" in css


def test_brand_svg_isometric_mark(client, tmp_path):
    home = client.get("/")
    assert home.status_code == 200
    home_html = home.data.decode("utf-8")
    assert "乐学" in home_html and "Joy" in home_html
    # Core master: exactly three planes and one gold twist around a real cutout.
    assert "brand-seal" in home_html
    assert 'class="brand-mark brand-mark--standard"' in home_html
    match = re.search(
        r'<svg\s+class="brand-mark[^"]*"[^>]*>(.*?)</svg>',
        home_html,
        re.S,
    )
    assert match, "brand SVG missing"
    mark_svg = match.group(0)
    assert mark_svg.count("<path") == 4
    assert mark_svg.count("brand-mark-plane brand-mark-plane-") == 3
    assert mark_svg.count('class="brand-mark-twist-gold"') == 1
    for shape in (
        "brand-mark-plane-light",
        "brand-mark-plane-mid",
        "brand-mark-plane-dark",
        "brand-mark-twist-gold",
    ):
        assert shape in mark_svg
    assert "M4 11 16 4 28 11 22.5 16 16 12 9.5 16Z" in mark_svg
    for forbidden in (
        "<circle",
        "<defs",
        "gradient",
        "filter",
        "opacity=",
        "stroke=",
        "brand-mark-bleed",
        "brand-mark-orbit",
        "brand-mark-band",
    ):
        assert forbidden not in mark_svg
    assert "brand-mark-ink" not in home_html
    assert "brand-crest" not in home_html
    assert '>悦</span>' not in home_html
    assert '>乐</span>' not in home_html
    # LXGW WenKai webfont dropped in favor of the modern system sans stack.
    assert "lxgw-wenkai" not in home_html
    assert "home-entry" in home_html

    # The same partial exposes micro and one-color production variants.
    with client.application.app_context():
        template = client.application.jinja_env.get_template("_brand_mark.html")
        micro = template.render(mark_variant="micro", mark_monochrome=True)
    assert "brand-mark--micro" in micro
    assert "brand-mark--monochrome" in micro
    assert micro.count("<path") == 4

    data_file = str(tmp_path / "landing_brand.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        landing = c.get("/")
        assert landing.status_code == 200
        landing_html = landing.data.decode("utf-8")
        assert "乐学" in landing_html and "Joy" in landing_html
        assert "record-sheet" in landing_html
        assert "landing-eyebrow" not in landing_html
        assert "landing-mesh" in landing_html
        assert "每一次作答" in landing_html and "都值得被看见" in landing_html
        assert "brand-text-only" in landing_html
        assert "landing-brand-stage" in landing_html
        assert "landing-brand-mark" in landing_html
        assert "brand-mark--hero" in landing_html
        assert "brand-mark-ground" in landing_html
        assert "brand-mark-lift" in landing_html
        assert 'data-parallax="mesh"' in landing_html
        assert "brand-mark-plane-light" in landing_html
        assert "brand-mark-twist-gold" in landing_html
        assert 'data-parallax="mark"' in landing_html
        assert "data-mobius-orbit" not in landing_html
        assert "brand-mark-gold-orbit" not in landing_html
        assert "brand-mark-bleed" not in landing_html
        assert "lxgw-wenkai" not in landing_html
        assert "Newsreader" in landing_html or "DM+Sans" in landing_html or "DM Sans" in landing_html
        assert "data-sheet-replay-btn" in landing_html
        login = c.get("/login")
        assert login.status_code == 200
        login_html = login.data.decode("utf-8")
        assert "乐学" in login_html and "Joy" in login_html
        assert 'class="brand-mark brand-mark--standard"' in login_html
        assert "brand-mark-plane-dark" in login_html
        assert "brand-mark-ground" not in login_html
        assert "brand-mark--hero" not in login_html
        assert "lxgw-wenkai" not in login_html
        assert "brand-mark-plane-light" in login_html
        assert "brand-mark-twist-gold" in login_html

def test_style_css_uses_modern_display_font(client):
    resp = client.get("/static/style.css")
    assert resp.status_code == 200
    css = resp.data.decode("utf-8")
    assert "--font-display:" in css
    display_line = next(
        line for line in css.splitlines() if line.strip().startswith("--font-display:")
    )
    assert "LXGW" not in display_line
    # Display type is a light sans stack; serif display (Newsreader) is removed
    assert "Newsreader" not in display_line
    assert "DM Sans" in display_line
    assert "PingFang SC" in display_line or "Songti SC" in display_line or "Noto Serif SC" in display_line
    # Three ink planes + one gold twist; only Landing owns depth presentation.
    assert "--logo-plane-light:" in css
    assert "--logo-plane-mid:" in css
    assert "--logo-plane-dark:" in css
    assert "--logo-gold:" in css
    assert "--logo-ground-shadow:" in css
    assert "--logo-size-micro:" in css
    assert "--logo-size-standard:" in css
    assert "--logo-size-hero:" in css
    assert ".brand-mark--micro" in css
    assert ".brand-mark--standard" in css
    assert ".brand-mark--hero" in css
    assert ".brand-mark-plane-light" in css
    assert ".brand-mark-plane-mid" in css
    assert ".brand-mark-plane-dark" in css
    assert ".brand-mark-twist-gold" in css
    assert ".brand-mark--monochrome" in css
    assert "currentColor" in css
    assert ".brand-mark-ground" in css
    assert ".brand-mark-lift" in css
    assert ".landing-brand-stage:hover .brand-mark-lift" in css
    assert "translateY(-2px)" in css
    assert "brand-mark-bleed" not in css
    assert "brand-mark-orbit" not in css
    assert "gold-orbit" not in css
    assert "offset-path" not in css
    assert "--logo-shadow" not in css
    mark_base = re.search(r"\.brand-mark \{(.*?)\}", css, re.S)
    assert mark_base
    assert "filter" not in mark_base.group(1)
    assert "brand-crest" not in css
    assert "Outfit" not in css
    assert "Stripe sparse" in css or "cold paper" in css
    assert ".ink-bridge" in css
    assert "--bridge-gold:" in css
    assert ".landing-feature-grid" in css
    assert ".landing-contract-console" in css
    assert "landing-title-card" in css
    assert "landing-projector-open" in css
    assert ".landing-mesh" in css
    assert ".landing-brand-stage" in css
    assert ".brand-mark-ground" in css
    assert ".brand-mark-lift" in css
    assert ".story-item" in css
    assert ".story-toggle" in css
    # Matte warm gold replaces bright gold; Stripe section rhythm + dark-mode props
    assert "#A07D3E" in css
    assert "#F5EFE2" in css
    assert "#8A6D35" in css
    assert "#B8952C" not in css
    assert "#FFD700" not in css
    assert '[data-theme="dark"]' in css
    assert ".theme-switch" in css
    assert ".section" in css
    assert ".landing-trust" in css
    assert ".landing-faq" in css

def test_accuracy_percent_on_homework_list(client):
    client.post(
        "/students",
        data={"action": "add", "stu_id": "S750", "name": "正确率生", "comment": ""},
        follow_redirects=True,
    )
    client.post(
        "/homework",
        data={
            "stu_id": "S750",
            "date": "2026-07-15",
            "content": "测",
            "module_name": "测",
            "accuracy": "0.75",
            "performance": "",
        },
        follow_redirects=True,
    )
    page = client.get("/homework")
    html = page.data.decode("utf-8")
    assert ">75%<" in html or ">75%" in html
    assert "0.7500" not in html


def test_user_edit_password_reset_hint(client):
    svc = client.application.config["AUTH_SERVICE"]
    target = svc.backend.get_user_by_username(DEFAULT_ADMIN_USERNAME)
    assert target is not None
    resp = client.get("/users/{0}".format(target.id))
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "填写后将立即重置该用户密码" in html
    assert "留空则不修改" not in html


def test_summary_shows_percent_not_raw_float(client):
    client.post(
        "/students",
        data={"action": "add", "stu_id": "S751", "name": "百分比生", "comment": ""},
        follow_redirects=True,
    )
    for acc, day in (("0.5", "2026-07-01"), ("0.6", "2026-07-02"), ("0.8", "2026-07-03")):
        client.post(
            "/homework",
            data={
                "stu_id": "S751",
                "date": day,
                "content": "测",
                "module_name": "测",
                "accuracy": acc,
                "performance": "",
            },
            follow_redirects=True,
        )
    resp = client.get("/summary?name=百分比生&n=3")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "上升" in html
    assert "50%" in html or "60%" in html or "80%" in html
    assert "0.5000" not in html
    assert "+0.0500" not in html
    # Chart config (ink/gold series color) lives in shared app.js now.
    assert 'id="summary-chart-data"' in html
    js = client.get("/static/app.js")
    assert js.status_code == 200
    js_body = js.data.decode("utf-8")
    assert "#0A2540" in js_body
    assert "#A07D3E" in js_body or "rgba(160,125,62" in js_body


def test_shared_app_js_served_and_included(client, tmp_path):
    version = client.application.config["STATIC_VERSION"]
    js = client.get("/static/app.js")
    assert js.status_code == 200
    body = js.data.decode("utf-8")
    for marker in (
        "initFormLoading",
        "initFilePreview",
        "initPhotoGradeTabs",
        "initSummaryCharts",
        "initMobileNav",
        "loadingText",
        "aria-busy",
        "data-mobile-nav",
    ):
        assert marker in body

    home = client.get("/")
    assert ('app.js?v={0}'.format(version)).encode("utf-8") in home.data
    assert b"defer" in home.data

    data_file = str(tmp_path / "landing_appjs.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        landing = c.get("/")
        assert landing.status_code == 200
        assert "app.js?v=".encode("utf-8") in landing.data


def test_mobile_nav_shell_single_dom_and_csrf_logout(client):
    """AC2–AC6: one nav DOM + menu shell; single CSRF logout; desktop classes kept."""
    home = client.get("/")
    assert home.status_code == 200
    html = home.data.decode("utf-8")

    assert 'data-mobile-nav' in html
    assert 'data-mobile-nav-toggle' in html
    assert 'id="nav-menu-btn"' in html
    assert 'aria-controls="primary-nav-panel"' in html
    assert 'aria-expanded="false"' in html
    assert 'id="primary-nav-panel"' in html
    assert 'data-mobile-nav-panel' in html
    assert 'data-mobile-nav-backdrop' in html
    assert 'class="js-ready"' in html or "js-ready" in html

    # Single source of truth: one primary nav, one logout form (AC3/AC4).
    assert html.count('aria-label="主导航"') == 1
    assert html.count('class="logout-form"') == 1
    assert html.count('action="/logout"') == 1
    assert 'name="_csrf_token"' in html

    # Desktop structure still present (AC6): 3 menus + single 策略参考 link.
    assert 'class="nav"' in html or 'class="nav "' in html or 'data-md-nav' in html
    assert "user-bar" in html
    assert "nav-menu-btn" in html
    assert "data-md-menu" in html
    assert "锦囊" not in html
    assert "更多" not in html
    assert "策略参考" in html
    assert 'href="/pedagogy"' in html
    assert "nav-text-link" in html
    assert "方法与技巧" not in html

    css = client.get("/static/style.css").data.decode("utf-8")
    assert "html.js-ready" in css
    assert "is-nav-open" in css
    assert "safe-area-inset" in css
    assert "flex-wrap: wrap" in css
    assert ".nav-menu-btn" in css
    assert ".md-menu" in css
    assert ".fluent-stack" not in css
    assert ".nav-text-link" in css
    assert "--touch-min" in css
    assert "--elev-card" in css


def test_summary_chart_data_json_xss_safe(client):
    import json
    import re

    payload = '</script><script>alert(document.cookie)</script>'
    client.post(
        "/students",
        data={"action": "add", "stu_id": "XSS1", "name": "注入生", "comment": ""},
        follow_redirects=True,
    )
    client.post(
        "/homework",
        data={
            "stu_id": "XSS1",
            "date": "2026-07-20",
            "content": payload,
            "module_name": "注入模块",
            "accuracy": "0.6",
            "performance": "",
        },
        follow_redirects=True,
    )
    resp = client.get("/summary?name=注入生")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    # Raw payload must not survive anywhere: Jinja escapes HTML output and
    # tojson escapes <, >, & inside the JSON script blob.
    assert payload not in html
    match = re.search(
        r'<script id="summary-chart-data" type="application/json">(.*?)</script>',
        html,
        re.S,
    )
    assert match, "summary chart data script tag missing"
    blob = match.group(1)
    assert "<" not in blob and "</" not in blob
    data = json.loads(blob)
    assert data[0]["accuracy_series"][0]["content"] == payload


def test_parent_home_scoped_no_global_stats(client):
    for stu_id, name in (("PA1", "绑定生"), ("PB2", "别家娃")):
        client.post(
            "/students",
            data={"action": "add", "stu_id": stu_id, "name": name, "comment": ""},
            follow_redirects=True,
        )
        client.post(
            "/homework",
            data={
                "stu_id": stu_id,
                "date": "2026-07-21",
                "content": "测",
                "module_name": "模块{0}".format(stu_id),
                "accuracy": "0.8",
                "performance": "",
            },
            follow_redirects=True,
        )
    client.post(
        "/defects",
        data={
            "action": "add_defect",
            "stu_id": "PB2",
            "module_name": "模块PB2",
            "reason": "概念不清",
            "freq": "1",
            "suggestion": "",
            "progress": "Not started",
        },
        follow_redirects=True,
    )

    # Flat home: no count-up stats chrome.
    admin_home = client.get("/")
    admin_html = admin_home.data.decode("utf-8")
    assert "data-count-to" not in admin_html
    assert "stats-row" not in admin_html
    assert "home-links" in admin_html

    svc = client.application.config["AUTH_SERVICE"]
    ok, _, msg = svc.create_user(
        "parent_stats", "Parent123", "parent", linked_student_ids=["PA1"]
    )
    assert ok, msg
    client.get("/logout")
    login = client.post(
        "/login",
        data={"username": "parent_stats", "password": "Parent123"},
        follow_redirects=True,
    )
    assert login.status_code == 200
    home = client.get("/")
    assert home.status_code == 200
    home_html = home.data.decode("utf-8")
    assert "data-count-to" not in home_html
    assert "锦囊" not in home_html

    # Parent student list remains scoped to linked students.
    students = client.get("/students")
    students_html = students.data.decode("utf-8")
    assert "绑定生" in students_html
    assert "别家娃" not in students_html


def test_csrf_token_rendered_in_mutating_forms(client, tmp_path):
    for path in (
        "/",
        "/students",
        "/homework",
        "/defects",
        "/knowledge-points",
        "/account",
        "/sync",
    ):
        resp = client.get(path)
        assert resp.status_code == 200
        assert 'name="_csrf_token"'.encode("utf-8") in resp.data, path

    data_file = str(tmp_path / "csrf_render.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        for path in ("/login", "/register"):
            resp = c.get(path)
            assert resp.status_code == 200
            assert 'name="_csrf_token"'.encode("utf-8") in resp.data, path


def test_pedagogy_requires_login(tmp_path):
    data_file = str(tmp_path / "pedagogy_anon.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        resp = c.get("/pedagogy", follow_redirects=False)
        assert resp.status_code in (302, 303)
        loc = resp.headers.get("Location") or ""
        assert "/login" in loc


def test_pedagogy_page_teacher_content(client):
    resp = client.get("/pedagogy")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "策略参考" in html
    assert "data-book-hero" not in html
    assert "bay-slider" not in html
    assert "data-story-accordion" in html
    assert "story-item" in html
    assert "间隔复习" in html
    assert "提取练习" in html
    assert "最近发展区" in html
    assert "形成性反馈" in html
    assert "先问后讲" not in html
    assert "看进步" not in html
    assert "Dunlosky" in html
    assert "主要阅读线索" in html
    assert "方法与技巧" not in html
    assert "笔记 · 即将推出" in html
    assert "阅读文献" in html
    assert 'aria-expanded="true"' in html
    assert "scholar.google.com" in html
    assert "data-reading-progress" in html
    assert "story-panel-inner" in html
    assert "data-story-notes" in html


def test_pedagogy_page_parent_content(client):
    svc = client.application.config["AUTH_SERVICE"]
    ok, _, msg = svc.create_user(
        "parent_ped", "Parent123", "parent", linked_student_ids=[]
    )
    assert ok, msg
    client.get("/logout")
    login = client.post(
        "/login",
        data={"username": "parent_ped", "password": "Parent123"},
        follow_redirects=True,
    )
    assert login.status_code == 200
    resp = client.get("/pedagogy")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "间隔复习" in html
    assert "提取练习" in html
    assert "先问后讲" in html
    assert "看进步" in html
    assert "story-panel-zpd" not in html
    assert "story-panel-formative" not in html
    # Reading list may still cite ZPD; story claims themselves must be absent.
    assert "最近发展区把任务" not in html
    assert "形成性反馈在过程中" not in html
    # Tip panel removed from nav; parent tips live on pedagogy page only.
    home = client.get("/")
    home_html = home.data.decode("utf-8")
    assert "锦囊" not in home_html
    assert "先问后讲" not in home_html


def test_pedagogy_styles_and_script_hooks(client):
    css = client.get("/static/style.css").data.decode("utf-8")
    for token in (
        ".story-item",
        ".story-panel",
        ".pedagogy-stories",
        ".pros-cons",
        "prefers-reduced-motion",
        ".record-sheet",
        ".ink-bridge",
        "--bridge-gold",
        ":focus-visible",
        "--touch-min",
        "--motion-fast",
        "--motion-med",
        "--motion-slow",
        "--ease-out",
        "--ease-spring",
        ".landing-cap-arrow",
        ".sheet-replay",
        ".brand-mark-lift",
        ".landing-fluid-layer",
        ".landing-scroll-stack",
        ".is-stack-active",
        "mesh-breath",
        "reading-progress",
        "is-dragover",
        "data-empty-breath",
        "@property --wash-x1",
        "ink-spread",
        "--field-grain-opacity",
        "var(--header-guest-bg)",
        ".paper-field",
    ):
        assert token in css, token
    # Quiet intensity: theme-relative grain (light ~60% of 0.085; dark ~60% of 0.14)
    assert '[data-field-intensity="quiet"]' in css
    assert "[data-theme=\"dark\"] .paper-field[data-field-intensity=\"quiet\"]" in css or (
        '[data-theme="dark"] .paper-field[data-field-intensity="quiet"]' in css
    )
    assert "--field-grain-opacity: 0.084" in css
    # No-JS rule grid stays visible (opacity 1 base; fade is js-ready enhancement only)
    rule_idx = css.find(".paper-field__rule {")
    assert rule_idx != -1
    rule_block = css[rule_idx : rule_idx + 500]
    assert "opacity: 1" in rule_block or "opacity:1" in rule_block
    # reduced-motion block must cover paper-field, home stagger, landing ink
    reduce_idx = css.find("@media (prefers-reduced-motion: reduce)")
    assert reduce_idx != -1
    reduce_slice = css[reduce_idx : reduce_idx + 5500]
    assert ".paper-field" in reduce_slice
    assert ".home-entry-list" in reduce_slice
    assert ".landing-ink" in reduce_slice
    assert "row-settle" in css
    assert ".landing-ink" in css
    assert "--domain-" in css
    js = client.get("/static/app.js").data.decode("utf-8")
    assert "initBookHero" not in js
    assert "initBaySlider" not in js
    assert "initLandingGlow" not in js
    assert "initCountUp" not in js
    assert "initLandingParallax" in js
    assert "initPaperField" in js
    assert "initInkWell" in js
    assert "initHomeStagger" in js
    assert "data-landing-ink" in js
    ink_js = client.get("/static/ink_fluid.js").data.decode("utf-8")
    assert "webglcontextlost" in ink_js
    assert "prefers-reduced-motion" in ink_js
    assert "InkFluid" in ink_js
    assert "mount" in ink_js
    assert "pointerRoot" in ink_js
    assert "ResizeObserver" in ink_js
    assert "orientationchange" in ink_js
    assert "visualViewport" in ink_js
    assert "maxBackingSize" in ink_js
    assert "clear: clear" in ink_js
    assert "resize: resize" in ink_js
    assert "seed: seed" not in ink_js
    assert "autoSeed: false" in js
    assert 'classList.add("is-settled")' in js
    assert "1960" in js
    assert "landing-static-cinema" in css
    assert "background-clip: text" in css
    assert ".landing-parent-cta" in css
    assert ".landing-teacher-entry" in css
    assert 'classList.add("has-ink")' in ink_js
    assert ".landing-ink.is-live.has-ink" in css
    assert "saveData" in js
    # visibility resume when tab becomes visible (mirror fluid)
    assert "visibilitychange" in js
    paper_idx = js.find("function initPaperField")
    assert paper_idx != -1
    paper_slice = js[paper_idx : js.find("function isLowEndDevice", paper_idx)]
    assert "document.hidden" in paper_slice
    assert "schedule()" in paper_slice
    assert "targetX" in paper_slice and "curX" in paper_slice
    assert "initMagneticButton" not in js
    assert "initStoryAccordion" in js
    assert "initMobileNav" in js
    assert "initNavMenus" in js
    for fn in (
        "initMotionSystem",
        "initLandingReveal",
        "initLandingParallax",
        "initLandingFluid",
        "initPaperField",
        "initInkWell",
        "initHomeStagger",
        "initInkBridge",
        "initLandingSheetPlay",
        "initLandingCapSheetLink",
        "initCapRipple",
        "initLandingScrollStack",
        "initScrollReveal",
        "initScrollBridge",
        "initReadingProgress",
        "initNavMotion",
        "initLangSwitchFade",
        "initThemeSwitch",
        "initEmptyBreath",
        "initChartDrawIn",
        "initDropzoneMotion",
        "initStickyShadow",
        "initProgressChipMotion",
        "initFilterBusy",
        "initDeleteRows",
        "initFlashEnhance",
        "initAnalysisTabs",
        "createStatusPoller",
    ):
        assert fn in js, fn
    assert "LxFeedback" in js
    assert "isLandingPage" in js
    assert "isHomePage" in js
    assert "initInkBridge();" in js
    assert "initLandingParallax();" in js
    assert "initLandingFluid();" in js
    assert "initPaperField();" in js
    assert "initInkWell();" in js
    assert "initHomeStagger();" in js
    assert "initCapRipple();" in js
    assert "initLandingScrollStack();" in js
    assert "initLandingFaq();" in js
    assert "initScrollBridge();" in js
    assert "if (isLandingPage() && !isHomePage())" in js
    assert "data-ink-bridge" in js
    assert "data-sheet-replay-btn" in js
    assert "data-mobius-orbit" not in js
    assert "gold-orbit" not in js
    assert "is-sprint" not in js
    assert '[data-parallax="mark"]' in js
    assert '[data-parallax="mesh"]' in js
    assert "deviceMemory" in js
    assert "Math.min(12," in js

    ped = client.get("/pedagogy")
    assert ped.status_code == 200
    ped_html = ped.data.decode("utf-8")
    assert "ink-bridge" in ped_html
    assert "ink-bridge--quiet" in ped_html
    assert "data-landing-ink" not in ped_html
    assert "data-ink-well" not in ped_html
    assert "reading-progress" in ped_html


def test_motion_hooks_on_biz_surfaces(client):
    photo = client.get("/photo-grade").data.decode("utf-8")
    assert "data-dropzone" in photo
    assert "dropzone-surface" in photo

    css = client.get("/static/style.css").data.decode("utf-8")
    assert ".table-wrap.is-scrolled" in css
    assert "badge-improving[data-progress-chip]" in css

    home = client.get("/").data.decode("utf-8")
    assert "data-main" in home
    assert "data-flash-list" in home


def test_lang_switch_en_and_zh(client, tmp_path):
    data_file = str(tmp_path / "lang_switch.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        zh = c.get("/").data.decode("utf-8")
        assert 'lang="zh-CN"' in zh
        assert "每一次作答" in zh and "都值得被看见" in zh
        assert "一份档案，六个可核对的观察窗" in zh
        assert "不是开发者 API，也不是黑盒评分" in zh
        assert "我是家长" in zh and "我是教师" in zh

        switched = c.get("/lang/en", follow_redirects=True)
        assert switched.status_code == 200
        en = switched.data.decode("utf-8")
        assert 'lang="en"' in en
        assert "Every answer" in en and "<em>deserves to be seen.</em>" in en
        assert "One archive, six inspectable windows" in en
        assert "not a developer API or a black-box score" in en
        assert "I’m a parent" in en
        assert "I’m a teacher" in en
        assert "How it works" in en
        assert "Record teaching follow-up workflow" in en
        for label in ("Homework records", "Learning gaps", "Recent change", "Conversation notes"):
            assert label in en
        assert "data-theme-switch" in en
        assert "Light" in en and "Dark" in en

        back = c.get("/lang/zh", follow_redirects=True)
        assert back.status_code == 200
        zh2 = back.data.decode("utf-8")
        assert 'lang="zh-CN"' in zh2
        assert "每一次作答" in zh2 and "都值得被看见" in zh2

    # Logged-in pedagogy EN strings
    client.get("/lang/en")
    ped = client.get("/pedagogy").data.decode("utf-8")
    assert "Strategy reference" in ped
    assert "Spaced practice" in ped or "retain facts" in ped
    assert "Read the literature" in ped
    assert "Notes · Coming soon" in ped
    nav = client.get("/").data.decode("utf-8")
    assert "Strategies" in nav or "Strategy reference" in nav
    assert "Log out" in nav
    client.get("/lang/zh")


def test_a11y_basics_focus_labels_and_motion(client, tmp_path):
    """Smoke: focus rings, control labels, reduced-motion, rem type scale."""
    css = client.get("/static/style.css").data.decode("utf-8")
    assert ":focus-visible" in css
    assert "outline: 2px solid var(--gold)" in css
    assert "prefers-reduced-motion" in css
    assert "--text-body:" in css
    assert "--touch-min:" in css
    assert "2.75rem" in css

    home = client.get("/")
    home_html = home.data.decode("utf-8")
    assert 'aria-label="主导航"' in home_html
    assert 'aria-haspopup="menu"' in home_html
    assert 'aria-expanded="false"' in home_html
    assert 'aria-live="polite"' in home_html
    assert "data-theme-switch" in home_html
    assert 'data-theme-set="dark"' in home_html

    data_file = str(tmp_path / "a11y_landing.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        landing = c.get("/").data.decode("utf-8")
        assert 'aria-label="产品介绍"' in landing
        assert "landing-how-title" in landing
        login = c.get("/login").data.decode("utf-8")
        assert "<label" in login
        assert 'type="password"' in login
        register = c.get("/register").data.decode("utf-8")
        assert "通行 Key" in register
        assert "<label" in register
