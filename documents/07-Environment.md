# 07 実行環境

動作環境、ライブラリ、導入と起動の方法は確定（R05、D11）。決定の理由は [仕様決定項目](03-Decisions.md) に示す。

## 動作環境

| 項目 | 内容 |
| --- | --- |
| OS | Windows 11 を正式対応とする。他の OS は、特定の OS に依存する処理を避けて作り、動作確認は初版の後に行う |
| Python | 3.12 以上。PATH に登録されていること。3.15.3 で動作を確認した |
| 配布の形 | ソースコードとバッチファイル。単体の exe は作らない |

## ライブラリ

容量とライセンスは、2026年12月17日時点の PyPI と公式リポジトリの情報による。容量は Windows 版のダウンロードの目安を示す。

| ライブラリ | 用途 | 導入 | 確認した版 | 容量 | ライセンス |
| --- | --- | --- | --- | --- | --- |
| NumPy | 音の合成と分析 | 必須 | 2.5.5 | 約 13 MB | BSD ほか |
| PySide6-Essentials | GUI | 必須 | 6.12.1 | 約 83 MB（shiboken6 を含む） | LGPL v3 など |
| sounddevice | 試聴 | 必須 | 0.5.6 | 約 1 MB | MIT |
| soundfile | Ogg Vorbis の書き出し | 任意 | 0.14.0 | 約 1 MB | BSD。内部の libsndfile は LGPL v2.1 |

- 導入する版は固定し、一覧をリポジトリで管理する。必須は `requirements.txt`、任意は `requirements-ogg.txt`、開発用は `ai_temporary/requirements-dev.txt` に書く。
- WAV の読み書きには、Python の標準ライブラリを使う。
- コマンドは、PySide6 と sounddevice を読み込まない。これらが必要なのは `rsm gui` と `rsm-gui.bat` に限る。soundfile は Ogg を扱うときだけ読み込む。
- sounddevice を利用できない場合は、再生機器が利用できない場合と同じ扱いにし、編集と書き出しは続けられるようにする。

### Ogg の品質

soundfile の `compression_level` に `1 - 品質 / 10` を渡す。品質6は0.4、品質10は0になる。品質を上げるとファイルが大きくなり、元の音との差が減ることを、実際の変換で確かめた。

長い音を soundfile に一度に渡すと、内部の処理が異常終了する（0.14.0 で30秒の音を渡して確認）。このため、4,096標本ずつに分けて渡す。

## 導入と起動

| ファイル | 役割 |
| --- | --- |
| `setup.bat` | 専用の Python 環境（`.venv`）をツールのフォルダ内に作り、ライブラリを導入する。`--dev` を指定すると開発用のライブラリも導入する |
| `rsm.bat` | コマンドを実行する |
| `rsm-gui.bat` | GUI を起動する。編集ファイルをドラッグして開くこともできる |

- `setup.bat` は、PATH に 3.12 以上の Python がない場合、警告と必要な版を示して終了する。Python 自体の導入は行わない。
- Python は PATH から探し、場所をバッチファイルに書かない。複数ある場合は、PATH で最初に見つかったものを使う。`setup.bat` は、PATH 上の場所と実際に使う Python の版を、絶対パスで表示する。
- PATH に Python がない場合は警告する。専用の環境が使えれば、`rsm.bat` と `rsm-gui.bat` は警告だけで動作を続ける。`rsm.bat` の警告と案内は標準エラー出力に書き、標準出力の JSON には混ぜない。
- 専用の環境は、作成に使った Python の場所を内部に記録する。その Python の削除などで動かなくなった場合は、PATH の Python の場所を示し、`setup.bat` の再実行を案内する。終了コードは 4 とする。
- `setup.bat` は、専用の環境が動かない場合と、PATH の Python と版（3.15 など）が違う場合に、環境を作り直す。
- 必須ライブラリの導入に失敗した場合はエラーで終了する。soundfile の導入だけが失敗した場合は警告し、残りの準備を完了する。
- `setup.bat` は繰り返し実行できる。既存の環境がある場合は、足りないライブラリと版の違いだけを直す。
- `rsm.bat` と `rsm-gui.bat` は、専用の環境がない場合、`setup.bat` の実行を案内して終了する。`rsm.bat` は、コマンドの終了コードをそのまま返す。
- PATH は自動で変更しない。登録しない場合は `rsm.bat` をパスで指定して実行する。登録方法は説明書に載せる。
- 編集や書き出しの最中に、ライブラリを自動で導入することはない。soundfile が未導入の場合は、基本仕様の [出力形式](02-Specification.md) に従い、注釈とインストールコマンドを示す。
- バッチファイルは、Windows のコマンド処理で正しく動くよう、改行を CRLF とする。その他のファイルは LF とし、どちらも Git の設定で固定する。

他の OS 向けのシェルスクリプトは、指示があるまで作成しない。

## マニュアルとリリースノート

どちらも HTML とし、通信なしでブラウザから直接開けるようにする。

- **マニュアル（`Manual/`）:** GUI の操作方法、AI が作成して人間が手直しするという基本の使い方、AI が使うコマンド、サンプルの試聴を載せる。試聴は `Samples/{サウンド名}.wav` を再生し、ファイルへのリンクも付ける。
- **リリースノート（`ReleaseNote/index.html`）:** 1つのファイルに、これまでの更新履歴を新しい順に載せる。版の見出し（`Version X.Y.Z`）の下に、日付（`yyyy/mm/dd`）と更新内容を並べる。時刻は書かず、同じ日付は 1 つにまとめる。
- 版を上げるのは、利用者の指示があったときだけとする。指示がなければ、更新履歴は最も新しい版の下に加える。
- 更新のたびに行うことは [開発方針](../AGENTS.md#更新のたびに行うこと) に示す。

## ライセンスの注意点

ライブラリは利用者の環境で導入し、ツールには同梱しない。exe にまとめて配布する場合や、ツールを公開・販売する場合は、ライセンス文の添付や LGPL の条件を改めて確認する。ツール自体は MIT ライセンスとし、直下に英語の原文（`LICENSE.txt`）と日本語の参考訳（`LICENSE.ja.txt`）を置く。効力を持つのは英語の原文とする。著作権者は DS-Works とする。

## 参照した資料

- [NumPy（PyPI）](https://pypi.org/project/numpy/)
- [PySide6-Essentials（PyPI）](https://pypi.org/project/PySide6-Essentials/)
- [sounddevice（PyPI）](https://pypi.org/project/sounddevice/)
- [soundfile（PyPI）](https://pypi.org/project/soundfile/)、[soundfile のソースコード](https://github.com/bastibe/python-soundfile/blob/master/soundfile.py)
- [libsndfile の Vorbis 処理](https://github.com/libsndfile/libsndfile/blob/master/src/ogg_vorbis.c)
