"""見本の記録を作る。設計5章の例に、置き換えと破棄、上位の書き直しによる失効、提案が要る補完、承認待ちを足す。

使い方: python make_sample.py <作るディレクトリ>
"""

import shutil
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parents[2] / "tests"
sys.path.insert(0, str(TESTS))

from sample import UTTERANCE_DOC, build_sample  # noqa: E402
from test_marks import add_statement, rewrite_fr1  # noqa: E402


def main(target):
    target = Path(target).resolve()
    if target.exists():
        shutil.rmtree(target)
    sample = build_sample(target)
    u = sample.uids

    old_key = add_statement(sample, u["br1_1"], "タスクのキーは連番にする。")
    sample.approve(old_key)
    new_key = add_statement(sample, u["br1_1"], "タスクのキーはUUIDにする。")
    sample.ledger("discard", old_key, "--text", "破棄してよい", "--source", UTTERANCE_DOC, "--replaced-by", new_key)

    plan = target / "docs/plan.md"
    text = "マイグレーションは夜間に流す。"
    plan.write_text(plan.read_text(encoding="utf-8") + f"\n- {text}\n", encoding="utf-8")
    from sample import tag_statement

    supplement = sample.ledger("register", "--doc", "docs/plan.md", "--origin", "補完", "--text", text)
    tag_statement(plan, text, supplement)

    rewrite_fr1(target)
    sample.ledger("import")
    print(target)


if __name__ == "__main__":
    main(sys.argv[1])
