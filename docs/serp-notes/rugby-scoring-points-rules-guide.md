# SERP分析メモ: ラグビー 得点 点数 ルール（rugby-scoring-points-rules-guide）

作成日: 2026-12-08 / レーン: P（部員向け定番・ルール）/ 類型: 観戦・大会ガイド系（cta: sponsor）

## 選定理由
- keyword-inventory の P1〜P30 は記事化がほぼ出尽くし。ルール系の未カバー（得点の種類と点数）を追加。
- 既存の `university-rugby-first-watch-guide`・`rugby-glossary-beginner-guide`・`rugby-hansoku-penalty-freekick-difference-guide` は得点に触れるが、得点の条件を主題にした記事は無し。ボーナスポイント記事は順位の勝ち点が主題で別意図。

## SERP確認（WebSearch 2回・2026-12-08）
- 上位に出る顔ぶれ: World Rugby ビギナーズガイド（得点）、日本ラグビーフットボール協会の観戦ガイドPDF、自治体・県のルール解説PDF、スポーツ解説ブログ（spocale等）、事典系（kotobank）、現代ビジネス系記事。
- 共通点（検索意図の正解）: トライ5・コンバージョン2・PG3・DG3・ペナルティトライ7の一覧と各条件。13人制との違いに触れるものもある。
- 欠けている要素（差別化）: 部員視点（キッカー分担・トライ位置とコンバージョン角度）、点差から必要な得点の読み方、大学リーグの実データ（7点差以内の試合数）、競技規則の試行扱い規定（コンバージョン60秒）の注意書き。

## 一次情報
- World Rugby Laws Law 8 Scoring（https://passport.world.rugby/laws-of-the-game/laws-by-number/8-scoring/）: 点数、ペナルティトライ（ポスト間・カード・コンバージョン無し）、コンバージョン位置、60秒は GLOBAL LAW TRIAL 表示、ドロップゴールとフリーキックの制限。
- World Rugby ビギナーズガイド（https://www.world.rugby/the-game/beginners-guide/points?lang=ja）

## 自サイト一次データ
- data/leagues/<league>/history/2025.json の matches から集計（7点差以内: 対抗戦A 7/28、リーグ戦1部 7/28、関西A 4/28、九州A 6/15）。得点内訳はデータに無いため内訳分析はしない旨を本文に明記。
- 内部リンク: /kanto-taiko-a/standings/、/kanto-league-1/schedule/、/kansai-a/standings/、/kyushu-a/standings/

## 注意
- 本文は15人制のみ。対象は README 記載の関東・関西・九州のリーグのみ。大学選手権等はカバーしていない。
- 協賛案件情報は載せない（cta帯はサイト側が自動描画）。
