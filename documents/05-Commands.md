# 05 コマンド仕様

コマンドの一覧、指定方法、結果の形式は確定（R02・R04・R06・R09、D08、D16）。決定の理由は [仕様決定項目](03-Decisions.md)、項目名は [編集ファイルの形式](04-EditFormat.md) に示す。導入と起動の方法は [実行環境](07-Environment.md) に示す。

この文書の例は、`rsm.bat` のあるフォルダを PATH に登録した場合の書き方である。登録しない場合は、`rsm` の代わりに `rsm.bat` のパスを指定する。

## コマンド一覧

| コマンド | 役割 | 主な指定 |
| --- | --- | --- |
| `rsm create <編集ファイル>` | 設定から編集ファイルを作る | `--input <JSON>` |
| `rsm show <編集ファイル>` | 現在の設定を返す | `--target <場所>`、`--include-samples` |
| `rsm edit <編集ファイル>` | 指定箇所だけを変更する | `--set <場所>=<値>`、`--operations <JSON>`、`--output <保存先>` |
| `rsm check <編集ファイル>` | 保存せずに妥当性を調べる | |
| `rsm analyze <編集ファイル>` | 合成結果の特徴を数値で返す | `--channel <ID>`、`--sections <数>`、`--interval <秒>` |
| `rsm render <編集ファイル>` | 音声を書き出す | `--output <音声ファイル>`、`--rate <Hz>`、`--quality <0〜10>` |
| `rsm import-sample <編集ファイル>` | PCM の素材を取り込む | `--tone <音色 ID>`、`--input <WAV>`、`--replace-source`、`--from <秒>`、`--to <秒>`、`--output <保存先>` |
| `rsm export-tone <編集ファイル>` | RetroMusicMaster 向け JSON を書き出す | `--tone <音色 ID>`、`--output <JSON>` |
| `rsm info [<対象>]` | 項目、範囲、初期値、接続方法、ひな型の一覧を返す | 対象は音源名など |
| `rsm gui [<編集ファイル>]` | GUI を起動する | |
| `rsm work begin\|note\|end` | AI の作業中に、GUI の操作を止める。詳細は [作業状態](#作業状態) | `<内容>`（`begin`、`note` で必須） |

- `create` で `--input` を省略すると、GUI の新規作成と同じく、初期値の PSG・SSG の音色1つと空のチャンネル1つを持つ設定にする。編集ファイルの名前は `.rsm.json` で終わる必要がある。
- `show` は保存された設定をそのまま返す。`--target` を指定すると、省略された項目を初期値で補って、その場所の値を返す。
- `show` は、PCM のサンプル本体を既定で省き、長さやサンプルレートなどの概要を返す。`--include-samples` を指定すると本体も返す。
- `render` は、出力先の拡張子が `.wav` なら WAV、`.ogg` なら Ogg Vorbis とする。拡張子がなければ `.wav` を付けて書き出し、実際のファイル名を結果の `file` で返す。その他の拡張子はエラーとする。長さの指定も発音区間もない効果音は書き出せない。
- `render` の `--rate` は22050、44100、48000から選び、既定は44100とする。`--quality` は Ogg 専用で、既定は6とする。WAV に指定した場合はエラーとする。
- `render` の結果の `clipping` は、Ogg では圧縮後の音も調べた値とする。圧縮だけが原因の場合も `clipping` の警告を返す。Ogg の場合は、使った `quality` も返す。
- `export-tone` は [音色 JSON の形式](08-ToneFormat.md) で書き出す。出力先に拡張子がなければ `.rtone.json` を付け、その他の拡張子はエラーとする。結果では、音源の種類を `source`、音高の有無を `pitch_mode` で返す。
- `gui` は起動するだけとし、AI による画面の操作は行わない。画面を表示できた時点で結果を返し、画面はその後も残る。編集ファイルに誤りがある場合は、起動せずにエラーを返す。
- `rsm --help` は使い方を、`rsm --version` はツール、合成エンジン、Python の版を返す。どちらも結果の形式は他のコマンドと同じとする。
- `info` は、対象を省くと使い方の流れと対象の一覧を返す。対象は `effect`（効果音の構造と変化曲線）、`example`（そのまま使える設定の例）、`analysis`（`analyze` の値の読み方と音作りの目安）、`operations`（`edit` の操作）と各音源名とする。
- 対話入力は待たない。

## 作業状態

AI の作業中は、GUI を暗くして人間の操作を止める。画面の動作は [GUI 仕様](06-GUI.md#ai-の作業中の表示) に示す。コマンドと動作は RetroMusicMaster の `rmm work` と揃える。

| コマンド | 内容 |
| --- | --- |
| `rsm work begin "<内容>"` | 作業を始め、内容を GUI に表示する。作業中なら内容だけを変える |
| `rsm work note "<内容>"` | 表示する内容を変える |
| `rsm work end` | 作業を終え、GUI の操作を戻す。作業中でなくても成功とし、作業中だったかを `ended` で返す |

- `begin` を呼ばずに `create`、`edit`、`import-sample` を実行した場合も、自動で作業を始める。編集ファイルを変えないコマンドと `--dry-run` では始めない。
- 作業は、複数のコマンドにまたがって `end` まで続く。コマンドが失敗しても、AI がやり直すまで続ける。
- 作業中のコマンドは、`show` や `render` も含めて、AI が動いている時刻を記録する。最後の記録から5分が過ぎたら、中断したものとして自動で解除する。解除後に AI が編集ファイルを変えると、もう一度作業を始める。
- 開いている画面に未保存の変更がある場合、`begin` と、作業を始めていない状態で編集ファイルを変えるコマンドは、画面で扱いが決まるまで待つ。「保存して始める」か「保存せずに始める」が選ばれたら続ける。「始めさせない」が選ばれるか、保存に失敗したら `work_refused`、90秒の間に答えがなければ `work_waiting` で断り、何も変えない。AI は、利用者に確かめてからやり直す。未保存の変更がなければ、待たずに始める。
- 待っている間の状態は `requested` とする。ほかのコマンドが待っている間の `begin` は、`work_waiting` で断る。
- 人間が GUI で強制解除した後は、編集ファイルを変えるコマンドを `work_released` で断り、何も変えない。AI は利用者に確かめ、`begin` からやり直す。`end` の後の新しい作業は断らない。
- 内容は1〜200文字とし、改行は空白に直す。
- 状態は、ツールのフォルダの `.rsm/work.json` に置く。編集ファイルごとには分けず、同じツールで開いたすべての GUI の操作を止める。
- 状態を記録できない場合も、編集ファイルの変更は続ける。
- 応答の終了などのときに、AI のアプリのフックから `tools/end_work.bat` を呼び、作業を終える。作曲では両方のツールを使うため、RetroMusicMaster とどちらのリポジトリで作業しても、両方を解除する。

| AI | 設定 | 呼び出すとき |
| --- | --- | --- |
| Claude Code | `.claude/settings.json` | 応答の終了、API のエラーによる中断、セッションの終了。利用者が応答を途中で止めた場合は呼ばれない |
| Codex | `.codex/hooks.json` | 応答の終了、利用者による中断、セッションの終了。利用者が Codex の `/hooks` で内容を確かめ、信頼するまでは動かない |
| その他 | なし | `rsm work end` か、5 分の自動の解除、強制解除で戻す |

- フックは、このツールのフォルダを開いた AI のアプリだけで働く。ツールの場所は `end_work.bat` 自身の場所から求め、AI ごとに違う環境変数に頼らない。Codex はツールの場所を伝えないため、Git の別名を使い、リポジトリの直下で実行する。
- 呼ばれた時刻、AI、イベント、結果を `.rsm/end_work.log` に新しいものから 50 件まで残す。フックが動いていない場合は、記録が増えないことで分かる。
- 失敗した場合は終了コード 1 を返す。2 は、AI に応答を続けさせる意味になるため返さない。Codex が誤りとして扱うため、標準出力には何も書かない。

## 入力の規則

- JSON の入力ファイルは UTF-8 とし、BOM があっても読み込む。`--input` と `--operations` に `-` を指定すると標準入力から読む。PowerShell では引用符や文字コードの問題を避けるため、ファイルでの指定を基本とする。
- 相対パスは、コマンドを実行したフォルダを基準とする。保存先のフォルダがない場合はエラーとし、自動では作らない。

### 上書きと事前確認

| コマンド | 既存ファイルの扱い |
| --- | --- |
| `edit`、`import-sample` | 元のファイルを更新する。`--output` を指定すると別のファイルに保存する |
| `create`、`render`、`export-tone`、`--output` での別名保存 | 既存ファイルがあればエラーとする。`--force` を指定すると上書きする |

ファイルを書き込むコマンドでは、`--dry-run` を指定すると保存せずに結果だけを返す。

## 変更箇所の指定

場所は、識別子と項目名を `.` でつないで書く。

| 例 | 対象 |
| --- | --- |
| `volume` | 効果音全体の音量 |
| `c1.volume` | チャンネル `c1` の音量 |
| `s2.pitch` | 発音区間 `s2` の音程 |
| `tones.lead.duty` | 音色 `lead` の矩形波の幅 |
| `tones.bell.operators.1.ratio` | 音色 `bell` のオペレーター1の周波数比 |
| `tones.organ.harmonics.3.level` | 音色 `organ` の3番目の倍音の強さ |

- オペレーターと倍音は1から数える。
- 変化曲線は、曲線全体を1つの値として置き換える。
- 効果音全体では `name`、`memo`、`duration`、`volume` だけを指定できる。音色の名前と説明は、`tones.bell.name` と `tones.bell.memo` で変える。音色、チャンネル、発音区間を丸ごと追加・削除する場合は、操作ファイルを使う。

### `--set` による変更

```powershell
rsm edit pickup.rsm.json --set s2.volume=0.5 --set s2.pitch=G6
```

複数を同時に指定できる。値は JSON として解釈し、できない場合は文字列とみなす。ただし、`{` または `[` で始まる値を解釈できない場合はエラーとする。PowerShell は引数の引用符を取り除くことがあるため、変化曲線は操作ファイルで指定する。

### 操作ファイルによる変更

`--operations` には、操作を順に並べた JSON を渡す。`--set` とは同時に指定できない。

```json
{
	"operations": [
		{ "op": "copy_tone", "from": "lead", "to": "lead_soft", "segments": [ "s2" ] },
		{ "op": "set", "path": "tones.lead_soft.duty", "value": 50 },
		{ "op": "resize", "id": "s2", "length": 0.5, "stretch": false }
	]
}
```

| `op` | 内容 | 項目 |
| --- | --- | --- |
| `set` | 値を設定する | `path`、`value` |
| `unset` | 指定を消して初期値に戻す。必須項目には使えない | `path` |
| `resize` | 発音区間の長さを変える | `id`、`length`、`stretch`（曲線を伸縮させるか。既定は `true`） |
| `add_channel` | チャンネルを末尾に追加する | `channel` |
| `add_segment` | 発音区間を追加する | `channel`（ID）、`segment` |
| `move_segment` | 発音区間を別のチャンネルへ移す | `id`、`channel`（ID） |
| `remove` | チャンネルまたは発音区間を削除する | `id` |
| `add_tone` | 音色を追加する | `name`、`tone` |
| `copy_tone` | 音色を複製する | `from`、`to`、`segments`（複製した音色に切り替える区間。省略可） |
| `rename_tone` | 音色 ID を変え、参照も更新する。表示用の名前は `set` で `name` を変える | `from`、`to` |
| `remove_tone` | 音色を削除する。参照する区間がある場合はエラーとする | `name` |
| `change_source` | 音色の音源を切り替える。`pcm` への切り替えはエラーとし、`import-sample` の使用を案内する | `tone`、`source` |
| `apply_template` | ひな型を適用する | `tone`、`template` |

- すべての操作を適用した後の状態を検証する。1つでも失敗した場合は、何も変更しない。操作の適用に失敗した場合は、何番目の操作かを `operation` で示す。
- 発音区間を縮めて曲線の複数の点が同じ時刻になった場合は、後の点だけを残す。
- 同じコマンドの中では、削除したチャンネルや発音区間の識別子を、追加したものに自動で付け直さない。
- `set` で `length` を変える場合は、`stretch` が `true` の `resize` と同じ動作にする。`source` を変える場合は `change_source` と同じ動作にする。

| 音源 | ひな型 |
| --- | --- |
| `wavetable` | `sine`、`triangle`、`saw`、`square` |
| `additive` | `saw`、`square`、`triangle`、`organ`、`bell` |

## PCM の取り込み

- 対応するサンプルレートは4,000〜192,000 Hz、ビット深度は8、16、24とする。
- 10秒を超える素材はエラーとする。`--from` と `--to` で使う範囲を指定すると、その部分だけを取り込む。
- `--tone` の音色がない場合は PCM の音色として新しく作る。PCM 以外の音色を指定した場合はエラーとし、`--replace-source` を指定すると PCM に切り替える。この場合、音源固有の設定と使えない曲線は、音源の切り替えと同じ規則で初期化・削除する。
- PCM の音色に取り込み直した場合は、前のサンプルに合わせた `start`、`end`、`loop`、`root_pitch` を初期値に戻す。
- 新しい効果音で PCM を使う場合は、`create` で区間のない編集ファイルを作り、`import-sample` で音色を追加してから、`edit` で区間を加える。

## 結果の形式

標準出力に、UTF-8 の JSON を1つだけ返す。入れ子のない短い値は1行にまとめる。

成功した場合:

```json
{
	"ok": true,
	"result": {
		"file": "pickup.rsm.json",
		"changed": [ { "path": "s2.volume", "before": 1, "after": 0.5 } ],
		"added": [],
		"removed": [],
		"saved": true
	},
	"warnings": []
}
```

- `edit` の `changed` は変わった値、`added` と `removed` は追加・削除したもの（`s3`、`tones.soft` など）を示す。省略された項目は初期値とみなして比べる。長さの変更などで効果音の長さが変わった場合は、`duration` も含める。
- 書き込むコマンドは、保存したかどうかを `saved` で示す。`--dry-run` では `false` になる。

失敗した場合は、見つかった誤りをまとめて返す。

```json
{
	"ok": false,
	"errors": [
		{
			"code": "out_of_range",
			"path": "tones.lead.duty",
			"value": 120,
			"allowed": { "min": 1, "max": 99 },
			"message": "矩形波の幅は1〜99で指定してください。"
		}
	]
}
```

- `path` では、識別子のないチャンネル、発音区間、曲線の点を、1から数えた順番で `channels.1.segments.2` のように示す。
- ファイルの失敗には `file`、JSON の誤りには `line` と `column`、未知の項目には似た項目名の `suggestion`、ライブラリの失敗にはインストールコマンドの `command` を、該当する場合に含める。
- `code` と `message` は必ず含める。`path`、`value`、`allowed` は、該当する場合に含める。
- 音割れ、音高が不明な素材の書き出し、音源の切り替えで削除した項目などは、成功の `warnings` に誤りと同じ形で返す。

### 終了コード

| コード | 意味 | AI の対応の例 |
| --- | --- | --- |
| 0 | 成功。警告がある場合も含む | 警告を確認する |
| 1 | 設定の誤り | 設定を直して再実行する |
| 2 | コマンドの引数の誤り | 引数を直して再実行する |
| 3 | ファイルの読み書きの失敗。既存ファイルがある場合も含む | 保存先や `--force` を確認する |
| 4 | 必要なライブラリがない | 利用者にインストールを案内する |
| 5 | 内部エラー | 利用者に報告する |
| 7 | 作業状態の不一致。6は RetroMusicMaster だけで使う | 強制解除された場合や、画面で始めさせなかった場合は、利用者に確かめてから `work begin` でやり直す |

### 主なエラーの種類

| `code` | 内容 | 終了コード |
| --- | --- | --- |
| `invalid_json` | JSON として読めない。行と位置を示す。項目名の重複も含む | 1 |
| `unsupported_version` | 対応していない新しい版 | 1 |
| `missing_field` | 必須項目がない。発音区間のない効果音の書き出しも含む | 1 |
| `unknown_field` | 未知の項目。似た項目名を示す | 1 |
| `invalid_type` | 値の種類が違う | 1 |
| `out_of_range` | 範囲外の値や個数、選択肢にない値、使えない名前、順番の誤り。長さの指定がなく、余韻を含めて30秒を超える場合も含む | 1 |
| `not_available_for_source` | その音源では使えない項目 | 1 |
| `unknown_reference` | 存在しない音色や ID | 1 |
| `duplicate_id` | ID の重複 | 1 |
| `segment_overlap` | 同じチャンネル内の発音区間の重複 | 1 |
| `tone_in_use` | 使用中の音色の削除 | 1 |
| `invalid_audio` | 取り込む WAV が対応していない形式、または壊れている | 1 |
| `invalid_argument` | 引数の誤り | 2 |
| `file_not_found`、`file_exists`、`read_failed`、`write_failed` | ファイルの読み書きの失敗 | 3 |
| `library_missing` | ライブラリの未導入。インストールコマンドを示す | 4 |
| `library_broken` | ライブラリを読み込めない、または Vorbis に対応していない。再インストール用のコマンドを示す | 4 |
| `internal_error` | 内部エラー | 5 |
| `work_released`、`not_working` | 人間による強制解除の後の変更、作業中でないときの `work note` | 7 |
| `work_refused`、`work_waiting` | 未保存の変更がある画面で、作業を始めさせなかった、または答えがなかった | 7 |

## 分析

### 返す値

| 範囲 | 項目名 | 内容 |
| --- | --- | --- |
| 全体 | `duration` | 長さ（秒） |
| 全体 | `peak_db` | 最大振幅（デシベル。出力できる上限を0とする） |
| 全体 | `clipping` | 音割れの有無 |
| 全体 | `safe_volume` | 音割れしない全体音量の値。音割れがない場合は `null` |
| 全体 | `silences` | 無音区間の開始と終了（秒）の一覧 |
| 時間ごと | `time` | 区分の開始時刻（秒） |
| 時間ごと | `level_db` | 音量（実効値のデシベル） |
| 時間ごと | `pitch_hz`、`pitch_note` | 推定した音高。音名から100分の5半音以上ずれている場合は、`C4+23` のようにずれも付ける |
| 時間ごと | `brightness_hz` | 明るさの目安（周波数成分の重心） |

- 時間ごとの値は、既定では全体を50区分にして返す。`--sections` では区分の数を1〜1,000、`--interval` では間隔を0.005秒以上で指定する。両方は同時に指定できない。間隔の指定で1,000区分を超える場合はエラーとする。
- 無音は、音量が -60 デシベル未満の状態が0.01秒以上続く部分とする。
- 無音の区分では、`level_db`、音高、明るさを `null` とする。全体が無音の場合は `peak_db` も `null` とする。
- 音高は合成した音から推定する。ノイズや重なった音などで判定できない区分は `null` とする。`--channel` でチャンネルを1つに絞ると、重なった音を個別に確かめられる。

### 出力例

数値は説明用であり、実際の合成結果ではない。

```json
{
	"ok": true,
	"result": {
		"duration": 0.48,
		"peak_db": -6.2,
		"clipping": false,
		"safe_volume": null,
		"silences": [],
		"sections": [
			{ "time": 0, "level_db": -9.1, "pitch_hz": 987.8, "pitch_note": "B5", "brightness_hz": 3200 },
			{ "time": 0.08, "level_db": -9.3, "pitch_hz": 1318.5, "pitch_note": "E6", "brightness_hz": 4100 }
		]
	},
	"warnings": []
}
```

## AI による作成の流れの例

```powershell
rsm info psg
rsm work begin "取得音を作成中"
rsm create pickup.rsm.json --input settings.json
rsm analyze pickup.rsm.json
rsm edit pickup.rsm.json --set s2.volume=0.5
rsm render pickup.rsm.json --output pickup.wav
rsm work end
rsm gui pickup.rsm.json
```

## 初版の対象外

- 複数ファイルの一括処理。コマンドを繰り返し呼び出して対応する。
- コマンドからの試聴。試聴は GUI で行う。
