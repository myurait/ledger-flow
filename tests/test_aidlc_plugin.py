"""aidlc-plugin/ の試験。AI-DLC の実物は無いので、上流 awslabs/aidlc-workflows のタグ v2.11.5 の書式（docs/reference/18-plugin-mechanism.md、docs/harness-engineering/06-sensors.md、plugins/test-pro/）に合わせた構成の検査と、ワーカーを bun で実際に起動する試験にする。
ワーカーの試験は、PATH を作り直して偽の ledger（シェルの組み込みコマンドだけのスクリプト）を置く。実物の ledger が PATH にあっても、試験の結果が変わらないようにするためである。"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

PLUGIN = Path(__file__).resolve().parent.parent / "aidlc-plugin" / "ledger-flow"
PHASES = ["ideation", "inception", "construction", "operation"]
SENSOR_IDS = ["ledger-write", "ledger-gate"]
ANCHORS = {"end-of-steps", "end-of-body", "after-preflight"}

# Markdown の成果物と質問ファイルを、記録ディレクトリの下に作るステージ。
# 除いたもの: 初期化の 3 ステージ（エージェントが書く Markdown が無い）、
# reverse-engineering（成果物が記録ディレクトリの外の codekb/ に入る）。
EXPECTED_STAGES = {
    "ideation": [
        "approval-handoff",
        "feasibility",
        "intent-capture",
        "market-research",
        "rough-mockups",
        "scope-definition",
        "team-formation",
    ],
    "inception": [
        "contract-design",
        "delivery-planning",
        "domain-design",
        "practices-discovery",
        "refined-mockups",
        "requirements-analysis",
        "units-generation",
        "user-stories",
    ],
    "construction": [
        "build-and-test",
        "ci-pipeline",
        "code-generation",
        "functional-design",
        "infrastructure-design",
        "nfr-design",
        "nfr-requirements",
    ],
    "operation": [
        "deployment-execution",
        "deployment-pipeline",
        "environment-provisioning",
        "feedback-optimization",
        "incident-response",
        "observability-setup",
        "performance-validation",
    ],
}

RECORD = "aidlc/spaces/default/intents/261013-search"
REQ = f"{RECORD}/inception/requirements-analysis/requirements.md"

CHECK_WITH_MARK = {
    "marks": [
        {
            "uid": "QA-abc12345",
            "origin": "承認",
            "reasons": [
                {
                    "parent": "ST-def67890",
                    "role": "前提",
                    "cause": "本文の改定",
                    "recorded_text": "検索の単位はタスクとする",
                    "current_text": "検索の単位はタスク\nグループとする",
                }
            ],
        },
        {
            "uid": "ST-zzz00000",
            "origin": "整理",
            "reasons": [],
        },
    ],
    "reports": [{"kind": "タグの無い記述", "uid": "", "detail": "docs/x.md の 3 行目"}],
}
MARK_LINE = (
    "失効: QA-abc12345 [承認] "
    "改定された上位: ST-def67890（前提）理由: 本文の改定 記録した時点: 「検索の単位はタスクとする」 現在: 「検索の単位はタスク グループとする」"
)
DOWNSTREAM_LINE = "失効: ST-zzz00000 [整理]"
REPORT_LINE = "報告（タグの無い記述）: docs/x.md の 3 行目"


def frontmatter(path):
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{path} に front matter が無い"
    head, _, body = text[4:].partition("\n---\n")
    return yaml.safe_load(head), body


def find_bun():
    found = shutil.which("bun")
    if found:
        return found
    fallback = Path.home() / ".bun" / "bin" / "bun"
    return str(fallback) if fallback.exists() else None


BUN = find_bun()


def test_A7_1_plugin_json_matches_upstream_shape():
    manifest = json.loads((PLUGIN / ".aidlc-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "ledger-flow"
    assert re.fullmatch(r"\d+\.\d+\.\d+", manifest["version"])
    assert manifest["dependencies"] == ["core"]
    assert manifest["aidlc"]["rulesLevel"] in {"org", "team", "project"}
    canonical = {"sensors": "sensors/", "tools": "tools/", "overlays": "contributions/", "memory": "memory/"}
    assert manifest["aidlc"]["contributes"] == canonical
    for directory in canonical.values():
        assert (PLUGIN / directory).is_dir()


def test_A7_1_sensor_manifests_have_the_upstream_required_fields():
    paths = sorted((PLUGIN / "sensors").iterdir())
    assert [p.name for p in paths] == [f"aidlc-{sensor_id}.md" for sensor_id in sorted(SENSOR_IDS)]
    for path in paths:
        match = re.fullmatch(r"aidlc-([a-z][a-z0-9-]*)\.md", path.name)
        assert match, f"{path.name} は上流の命名の決まりに合わない"
        meta, _ = frontmatter(path)
        for key in ("id", "kind", "command", "default_severity", "description"):
            assert key in meta, f"{path.name} に {key} が無い"
        assert meta["id"] == match.group(1)
        assert meta["kind"] == "deterministic"
        assert meta["default_severity"] == "advisory"
        assert meta["fire_on"] in {"write", "gate"}
        assert meta["command"] == f"bun {{{{HARNESS_DIR}}}}/tools/aidlc-sensor-{meta['id']}.ts"
        assert (PLUGIN / "tools" / f"aidlc-sensor-{meta['id']}.ts").is_file()
        assert list(meta["input_schema"]) == ["output_path", "stage_slug"]
        assert isinstance(meta["timeout_seconds"], int) and meta["timeout_seconds"] > 5


def test_A7_6_sensor_fire_timing():
    write, _ = frontmatter(PLUGIN / "sensors" / "aidlc-ledger-write.md")
    gate, _ = frontmatter(PLUGIN / "sensors" / "aidlc-ledger-gate.md")
    assert write["fire_on"] == "write" and write["matches"]
    assert gate["fire_on"] == "gate"


def test_A7_6_contributions_cover_the_expected_stages_and_name_real_sensors():
    found = {}
    for path in sorted((PLUGIN / "contributions").rglob("*.md")):
        relative = path.relative_to(PLUGIN / "contributions")
        assert len(relative.parts) == 2, f"{relative} は contributions/<phase>/<slug>.md の形ではない"
        phase, name = relative.parts
        assert phase in PHASES
        found.setdefault(phase, []).append(path.stem)
        meta, body = frontmatter(path)
        assert meta["target"] == path.stem
        assert meta["plugin"] == "ledger-flow"
        assert meta["adds"] == {"sensors": SENSOR_IDS}
        for sensor_id in meta["adds"]["sensors"]:
            assert (PLUGIN / "sensors" / f"aidlc-{sensor_id}.md").is_file()
        anchors = [fragment["anchor"] for fragment in meta["fragments"]]
        assert set(anchors) <= ANCHORS
        for anchor in anchors:
            assert f"## fragment: {anchor}" in body
    assert found == EXPECTED_STAGES


def test_A7_3_rules_have_no_lock_or_setting_lines():
    text = (PLUGIN / "memory" / "rules.md").read_text(encoding="utf-8")
    assert "## Guard Policy" not in text
    for line in text.splitlines():
        assert not re.match(r"\s*(Mode|Methodology|Ordering):", line)
    assert not re.search(r"^# ", text, re.MULTILINE)
    for needle in ("ledger ask", "--premise", "ledger register", "ledger approve", "ledger discard", "一次回答", "承認", "失効"):
        assert needle in text


def test_A7_3_rules_name_where_the_approving_utterance_is_taken_from():
    text = (PLUGIN / "memory" / "rules.md").read_text(encoding="utf-8")
    for needle in ("--prompt <発言の番号>", "ledger prompts", "ledger init --hooks", "--source <監査ログのファイル>"):
        assert needle in text


def test_the_two_workers_differ_only_in_their_own_name():
    def normalized(sensor_id):
        text = (PLUGIN / "tools" / f"aidlc-sensor-{sensor_id}.ts").read_text(encoding="utf-8")
        return text.replace(sensor_id, "ID")

    assert normalized("ledger-write") == normalized("ledger-gate")


@pytest.fixture(params=SENSOR_IDS)
def worker(request):
    return PLUGIN / "tools" / f"aidlc-sensor-{request.param}.ts"


@pytest.fixture
def bin_dir(tmp_path):
    directory = tmp_path / "bin"
    directory.mkdir()
    return directory


def install_fake_ledger(bin_dir):
    script = bin_dir / "ledger"
    script.write_text(
        "#!/bin/sh\n"
        'echo "$*" >> "$FAKE_LEDGER_LOG"\n'
        'if [ "$FAKE_LEDGER_FAIL" = "$1" ]; then\n'
        '  echo "エラー: 壊れた" >&2\n'
        "  exit 1\n"
        "fi\n"
        'if [ "$1" = "aidlc" ]; then\n'
        '  printf "%s\\n" "$FAKE_LEDGER_IMPORT"\n'
        "fi\n"
        'if [ "$1" = "check" ]; then\n'
        '  printf "%s\\n" "$FAKE_LEDGER_CHECK"\n'
        "fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    script.chmod(0o755)


def fire(worker, tmp_path, bin_dir, output_path, check=None, fail=None, args=None, import_output=""):
    log = tmp_path / "ledger.log"
    env = {
        **os.environ,
        "PATH": str(bin_dir),
        "FAKE_LEDGER_LOG": str(log),
        "FAKE_LEDGER_IMPORT": import_output,
        "FAKE_LEDGER_CHECK": check if isinstance(check, str) else json.dumps(check or {"marks": [], "reports": []}, ensure_ascii=False),
        "FAKE_LEDGER_FAIL": fail or "",
    }
    command = [BUN, str(worker)] + (args if args is not None else ["--stage", "requirements-analysis", "--output-path", output_path])
    done = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return done, calls


def assert_one_json_line(done, passed=True):
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert len(lines) == 1, done.stdout
    result = json.loads(lines[0])
    assert result["pass"] is passed
    assert isinstance(result["findings"], list)
    assert isinstance(result["findings_count"], int)
    return result


@pytest.mark.skipif(BUN is None, reason="bun が見つからない")
class TestWorker:
    def test_A7_6_marks_and_reports_fail_the_sensor_and_become_findings(self, worker, tmp_path, bin_dir):
        install_fake_ledger(bin_dir)
        done, calls = fire(worker, tmp_path, bin_dir, REQ, check=CHECK_WITH_MARK)
        result = assert_one_json_line(done, passed=False)
        assert result["findings"] == [MARK_LINE, DOWNSTREAM_LINE, REPORT_LINE]
        assert result["findings_count"] == 3
        assert calls == [f"aidlc import --record {RECORD}", "import", "check --json"]

    def test_A7_6_取り込みの報告の行は印と報告より前に入り_passを偽にする(self, worker, tmp_path, bin_dir):
        install_fake_ledger(bin_dir)
        output = "取り込み: 質問 2 件\n報告: 回答の対象の質問が見つかりません: q1.md\n報告: ゲートの承認の記述がありません"
        done, calls = fire(worker, tmp_path, bin_dir, REQ, check=CHECK_WITH_MARK, import_output=output)
        result = assert_one_json_line(done, passed=False)
        assert result["findings"] == [
            "報告: 回答の対象の質問が見つかりません: q1.md",
            "報告: ゲートの承認の記述がありません",
            MARK_LINE,
            DOWNSTREAM_LINE,
            REPORT_LINE,
        ]
        assert result["findings_count"] == 5
        assert calls == [f"aidlc import --record {RECORD}", "import", "check --json"]

    def test_A7_6_取り込みの報告の行だけでもpassは偽になる(self, worker, tmp_path, bin_dir):
        install_fake_ledger(bin_dir)
        done, _ = fire(worker, tmp_path, bin_dir, REQ, import_output="報告: 例の報告")
        result = assert_one_json_line(done, passed=False)
        assert result["findings"] == ["報告: 例の報告"]
        assert result["findings_count"] == 1

    def test_A7_6_報告で始まらない取り込みの出力の行は結果に入れない(self, worker, tmp_path, bin_dir):
        install_fake_ledger(bin_dir)
        done, _ = fire(worker, tmp_path, bin_dir, REQ, import_output="取り込み: 質問 2 件\n  報告: 先頭が空白の行")
        result = assert_one_json_line(done)
        assert result == {"pass": True, "findings": [], "findings_count": 0}

    def test_A7_6_reports_only_fail_the_sensor(self, worker, tmp_path, bin_dir):
        install_fake_ledger(bin_dir)
        check = {"marks": [], "reports": [{"kind": "k", "uid": "u1", "detail": "d"}]}
        done, _ = fire(worker, tmp_path, bin_dir, REQ, check=check)
        result = assert_one_json_line(done, passed=False)
        assert len(result["findings"]) == 1
        assert result["findings_count"] == 1

    def test_A7_6_clean_check_passes_with_no_findings(self, worker, tmp_path, bin_dir):
        install_fake_ledger(bin_dir)
        done, _ = fire(worker, tmp_path, bin_dir, REQ)
        result = assert_one_json_line(done)
        assert result == {"pass": True, "findings": [], "findings_count": 0}

    def test_record_dir_keeps_the_prefix_of_an_absolute_path(self, worker, tmp_path, bin_dir):
        install_fake_ledger(bin_dir)
        done, calls = fire(worker, tmp_path, bin_dir, f"/work/project/{REQ}")
        assert_one_json_line(done)
        assert calls[0] == f"aidlc import --record /work/project/{RECORD}"

    def test_questions_file_of_a_unit_stage_finds_the_same_record(self, worker, tmp_path, bin_dir):
        install_fake_ledger(bin_dir)
        path = f"{RECORD}/construction/unit-a/functional-design/functional-design-questions.md"
        done, calls = fire(worker, tmp_path, bin_dir, path)
        assert_one_json_line(done)
        assert calls[0] == f"aidlc import --record {RECORD}"

    def test_without_a_record_dir_it_skips_the_aidlc_import(self, worker, tmp_path, bin_dir):
        install_fake_ledger(bin_dir)
        done, calls = fire(worker, tmp_path, bin_dir, "somewhere/intents/notes.md")
        assert_one_json_line(done)
        assert calls == ["import", "check --json"]

    @pytest.mark.parametrize("path", [f"{RECORD}/audit/host-1.md", "aidlc/spaces/default/intents/.aidlc-engine/sensors/x/y.md"])
    def test_engine_internal_files_are_left_alone(self, worker, tmp_path, bin_dir, path):
        install_fake_ledger(bin_dir)
        done, calls = fire(worker, tmp_path, bin_dir, path)
        result = assert_one_json_line(done)
        assert result["findings"] == []
        assert calls == []

    def test_A7_9_missing_ledger_exits_127_with_empty_stdout(self, worker, tmp_path, bin_dir):
        done, calls = fire(worker, tmp_path, bin_dir, REQ)
        assert done.returncode == 127, done.stderr
        assert done.stdout == ""
        assert calls == []

    @pytest.mark.parametrize("failing", ["aidlc", "import", "check"])
    def test_failing_ledger(self, worker, tmp_path, bin_dir, failing):
        install_fake_ledger(bin_dir)
        done, calls = fire(worker, tmp_path, bin_dir, REQ, fail=failing)
        result = assert_one_json_line(done, passed=False)
        assert len(result["findings"]) == 1
        assert "失敗した" in result["findings"][0]
        assert "エラー: 壊れた" in result["findings"][0]
        assert calls[-1].split()[0] == failing

    def test_check_output_that_is_not_json(self, worker, tmp_path, bin_dir):
        install_fake_ledger(bin_dir)
        done, _ = fire(worker, tmp_path, bin_dir, REQ, check="これはJSONではない")
        result = assert_one_json_line(done, passed=False)
        assert len(result["findings"]) == 1
        assert "JSON" in result["findings"][0]
        assert result["findings_count"] == 1

    def test_missing_output_path(self, worker, tmp_path, bin_dir):
        install_fake_ledger(bin_dir)
        done, calls = fire(worker, tmp_path, bin_dir, REQ, args=["--stage", "requirements-analysis"])
        result = assert_one_json_line(done)
        assert len(result["findings"]) == 1
        assert calls == []
