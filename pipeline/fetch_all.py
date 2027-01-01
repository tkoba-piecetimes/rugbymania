# -*- coding: utf-8 -*-
"""関東・関西・九州の3地区を順番に取得する（全国対応）。

1地区の取得失敗（協会サイトのリニューアル等）でほかの地区を止めないよう、地区ごとに失敗を受け止め、
前回取得済みのデータ（season_syncは成功分を消さない）を残して続ける。失敗が1つでもあれば非0で終了する。
ワークフローはサイトの公開まで進めてからジョブを失敗にする。
"""
import sys
import traceback

import fetch_kansai
import fetch_kyushu
import fetch_rugby
import fetch_univ_championship
from common import report_failure


def main() -> int:
    regions = [
        ("関東（rugby.or.jp）", fetch_rugby.main),
        ("関西（rugby-kansai.or.jp）", fetch_kansai.main),
        ("九州（rugby-kyushu.jp）", fetch_kyushu.main),
    ]
    failed = []
    for name, run in regions:
        print(f"=== {name} ===")
        try:
            run()
        except Exception as exc:
            traceback.print_exc()
            failed.append(name)
            report_failure("ラグビーの取り込み失敗", f"{name} の取得に失敗。前回の内容を残します: {exc}")
    # 全国大会（大学選手権）。地区の取得が失敗しても実行する
    print("=== 全国大学選手権（rugby-japan.jp） ===")
    championship_failed = fetch_univ_championship.main()
    return 1 if failed or championship_failed else 0


if __name__ == "__main__":
    sys.exit(main())
