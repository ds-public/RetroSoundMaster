# 14 AI 向けトーン作成マニュアル

AI がコマンドだけで BGM 用のトーンを作り、RetroMusicMaster に登録するための手順書。通常の作業は、この文書だけで完結する。`rsm info` や他の仕様書は、ここにない項目を使うときだけ読む。

トーンは、RetroMusicMaster で「音色」と呼ぶもので、`.rtone.json` に書き出して渡す。ゲームの SE などに使う、編集ファイル全体の音色の作成は対象外とする。その場合は `rsm info` を起点にする。

## 先にプリセットを探す

トーンを作る前に、次の順で索引を検索する。索引がない場合は次へ進む。

1. `RetroMusicMaster/preset_tones/preset_tones.json`
2. `RetroSoundMaster/preset_tones/preset_tones.json`

使えるトーンは、そのまま `rmm import-tone` で登録する。曲のフォルダの `tones` にコピーされるため、手作業でのコピーは要らない。

```powershell
$rsm = "D:\Development\RetroSoundMaster"
$rmm = "D:\Development\RetroMusicMaster"
$song = "$rmm\Output\town\town"

# 1行が1トーンなので、用途や特徴の語で絞り込める
Select-String -Path "$rsm\preset_tones\preset_tones.json" -Pattern "町" -Encoding utf8

& "$rmm\rmm.bat" import-tone "$song.rmm.json" --revision 1 --input "$rsm\preset_tones\PSG\lead_pulse.rtone.json" --input "$rsm\preset_tones\Wave\bass_triangle.rtone.json"
```

値を少し直せば使える場合は、索引の `edit_source` にある編集ファイルから、次の手順で作る。合うものがないトーンだけを新しく作る。索引の項目と管理の規則は [開発方針](../AGENTS.md#プリセットトーン) に示す。

## 最短手順

プリセットをそのまま使わないトーンについて行う。

1. 下の[ひな型](#ひな型)から、曲に必要なトーンを選ぶ。
2. ひな型を曲のフォルダへ `曲名.rsm.json` として複製し、曲に合わせて値を直す。
3. `rsm analyze` で確かめる。
4. 使うトーンだけを `rsm export-tone` で書き出す。
5. `rmm import-tone` でまとめて登録する。

PowerShell での例を示す。先頭の4行だけを曲に合わせて変える。曲（`.rmm.json`）は、先に `rmm create` で作っておく。

```powershell
$rsm = "D:\Development\RetroSoundMaster"
$rmm = "D:\Development\RetroMusicMaster"
$song = "$rmm\Output\town\town"
$tones = "lead_pulse", "pad_soft", "bass_fm", "kick", "snare", "hat_closed"

# ひな型を複製しながら、値を直す
& "$rsm\rsm.bat" edit "$rsm\preset_tones\bgm_tones.rsm.json" --output "$song.rsm.json" --set tones.lead_pulse.duty=12.5 --set tones.pad_soft.envelope.attack=0.1

# 1行が1トーンになる。並びはひな型の表と同じ
& "$rsm\rsm.bat" analyze "$song.rsm.json" --sections 23

# 使うトーンだけを書き出し、まとめて登録する
$out = "$rmm\ai_temporary\tones\$( Split-Path $song -Leaf )"
New-Item -ItemType Directory -Force $out | Out-Null
$inputs = foreach( $tone in $tones ) { & "$rsm\rsm.bat" export-tone "$song.rsm.json" --tone $tone --output "$out\$tone" --force | Out-Null ; "--input" ; "$out\$tone.rtone.json" }
& "$rmm\rmm.bat" import-tone "$song.rmm.json" --revision 1 @inputs
```

- `rsm edit` を実行すると、RetroSoundMaster の画面は操作できなくなる。トーンを作り終えたときと中断するときは、`& "$rsm\rsm.bat" work end` で戻す。
- 値を直さない場合も `--set` か `--operations` が必要になる。そのまま使うときは、ファイルを複製する。
- `--revision` には、直前の `rmm` の結果にある `revision` を渡す。
- トーン ID は、書き出したファイル名（`lead_pulse` など）になる。
- 画面に示す名前と説明は、トーンの `name` と `memo` で決まる。新しく作ったトーンや役割を変えたトーンには、`--set tones.lead_pulse.name=主旋律 --set tones.lead_pulse.memo=明るい矩形波` のように日本語で付ける。
- 登録すると、曲のフォルダの `tones` にトーンが複製される。`build` に書き出したファイルは残さなくてよい。
- `曲名.rsm.json` はトーンの編集元になるため、曲と一緒に残す。

### 登録したトーンを直す

`曲名.rsm.json` を直して書き出し直し、`--replace` を付けて登録する。トラックへの割り当ては変わらない。

```powershell
& "$rsm\rsm.bat" edit "$song.rsm.json" --set tones.lead_pulse.envelope.release=0.12
& "$rsm\rsm.bat" export-tone "$song.rsm.json" --tone lead_pulse --output "$out\lead_pulse" --force
& "$rmm\rmm.bat" import-tone "$song.rmm.json" --revision 2 --replace --input "$out\lead_pulse.rtone.json"
```

## ひな型

[bgm_tones.rsm.json](../preset_tones/bgm_tones.rsm.json) に、次の23種類がある。元のファイルは書き換えず、必ず複製して使う。

音量は、`rmm import-tone` が返す `level_db`（C4 を最大の強さで鳴らした値）である。

| トーン ID | 音源 | 用途と特徴 | 音量（dB） |
| --- | --- | --- | --- |
| `lead_pulse` | `psg` | 主旋律。明るく細めの矩形波 | -11.7 |
| `lead_square` | `psg` | 主旋律。丸く太い矩形波 | -5.9 |
| `arp_pulse` | `psg` | 分散和音、副旋律。細く短い | -19.7 |
| `pluck_square` | `psg` | 減衰する撥弦風。ハープ、ピチカート | -10.0 |
| `lead_fm` | `opn` | 主旋律。張りのある FM | -14.3 |
| `brass_fm` | `opn` | 金管風。遅れて明るくなる | -14.5 |
| `flute` | `additive` | 笛風。柔らかい主旋律 | -8.4 |
| `pad_soft` | `wavetable` | 和音の持続音。丸い | -9.8 |
| `strings_fm` | `opl2` | 弦風の持続音。和音、対旋律 | -10.7 |
| `organ` | `additive` | オルガン風の和音 | -8.3 |
| `epiano` | `dx7` | 電子ピアノ風の和音 | -9.3 |
| `bell` | `opl2` | 鐘。余韻が長い | -7.8 |
| `marimba` | `opl2` | 木琴風。短く減衰する | -13.5 |
| `guitar_dist` | `opl3` | 歪んだギター風。単音か5度で使う | -5.6 |
| `bass_fm` | `opn` | 低音。芯のある FM | -11.4 |
| `bass_triangle` | `wavetable` | 低音。階段状の三角波 | -7.3 |
| `bass_pulse` | `psg` | 低音。倍音の多い矩形波 | -13.1 |
| `kick` | `opl2` | バスドラム。A1 前後で鳴らす | -17.7 |
| `tom` | `opl2` | タム。A2 前後で、音高を変えて並べる | -15.2 |
| `snare` | `psg` | スネア。G3 前後で鳴らす | -16.2 |
| `hat_closed` | `psg` | 閉じたハイハット。音高なし | -20.4 |
| `hat_open` | `psg` | 開いたハイハット。音高なし | -12.6 |
| `crash` | `psg` | クラッシュシンバル。音高なし | -6.9 |

ひな型は分析した数値で確かめたもので、楽器に似ているかどうかは人間の試聴による確認を受けていない。

### 編成の例

| 雰囲気 | 主旋律 | 和音、副旋律 | 低音 |
| --- | --- | --- | --- |
| 8ビットの家庭用ゲーム機風 | `lead_pulse` | `arp_pulse` | `bass_triangle` |
| 16ビットの FM 音源風 | `lead_fm`、`brass_fm` | `epiano`、`strings_fm` | `bass_fm` |
| 町、草原 | `flute`、`lead_square` | `pluck_square`、`pad_soft` | `bass_triangle` |
| 戦闘 | `brass_fm`、`lead_pulse` | `guitar_dist` | `bass_pulse`、`bass_fm` |
| 神秘的、悲しい | `bell`、`flute` | `strings_fm`、`pad_soft` | `bass_triangle` |

## 狙いに合わせて直す

| したいこと | 直す項目 |
| --- | --- |
| 歯切れよくする | `release` を 0.02〜0.06 に下げる。打楽器や撥弦では `decay` も下げる |
| 余韻を残す | `release` を 0.2〜0.6 に上げる |
| 柔らかく始める | `attack` を 0.03〜0.15 に上げる。速いフレーズでは上げすぎない |
| 弾いた後に消える音にする | `sustain` を 0、`decay` を 0.3〜2 にする |
| 矩形波を細く、鋭くする | `duty` を 25、12.5 と下げる。50 が最も太い |
| FM を明るく、硬くする | `modulation` か、変調側の `level` を上げる。0.2〜0.5 が扱いやすく、0.7 以上は激しく歪む |
| FM をざらつかせる | `feedback` を 0.3〜0.6 に上げる |
| FM を金属的にする | 変調側の `ratio` を 3.5 などの整数でない値か、7、14 などの大きい値にする |
| 加算合成を明るくする | `brightness` か、高い `harmonics` の `level` を上げる |
| ノイズを低く、重くする | `noise_rate` を下げる |
| 長い音を揺らす | `vibrato` の `depth` を 0.1〜0.3、`delay` を 0.25〜0.5 にする |

音程の動き、強弱、フレーズごとの変化はトーンに含まれない。RetroMusicMaster の音符と変化曲線（`add_vibrato`、`add_slide` など）で付ける。

### 場所の書き方

| 例 | 対象 |
| --- | --- |
| `tones.lead_pulse.duty` | 矩形波の幅 |
| `tones.lead_pulse.envelope.release` | 余韻 |
| `tones.bass_fm.operators.1.level` | FM のオペレーター1の強さ。番号は1から数える |
| `tones.bell.operators.2.envelope.decay` | オペレーター2の減衰 |
| `tones.organ.harmonics.3.level` | 3番目の倍音の強さ |

### トーンを加える、複製する

配列やオブジェクトは、端末が引用符を取り除くことがあるため、UTF-8 の操作ファイルに書き、`rsm edit 曲名.rsm.json --operations 操作.json` で渡す。`--set` とは同時に使えない。

```json
{
	"operations": [
		{ "op": "copy_tone", "from": "lead_pulse", "to": "lead_echo" },
		{ "op": "set", "path": "tones.lead_echo.envelope.sustain", "value": 0.4 },
		{
			"op": "add_tone", "name": "glass",
			"tone": {
				"source": "opl2",
				"operators": [
					{ "ratio": 3.5, "level": 0.3, "envelope": { "attack": 0, "decay": 0.8, "sustain": 0, "release": 0.5 } },
					{ "ratio": 1, "level": 1, "envelope": { "attack": 0, "decay": 1.5, "sustain": 0, "release": 0.8 } }
				]
			}
		}
	]
}
```

加えたトーンは、確認用の区間がないため `analyze` に現れない。既存の区間に割り当てて確かめる。

```powershell
& "$rsm\rsm.bat" edit "$song.rsm.json" --set s1.tone=glass --set s1.pitch=A5
```

## 音源の要点

時間は秒、音量は0〜1で指定する。音量は値の2乗が振幅になり、0.7 で約 -6 dB、0.5 で約 -12 dB になる。省略した項目は初期値になる。

| `source` | 向いている音 | 主な項目 |
| --- | --- | --- |
| `psg` | 矩形波の旋律、ノイズの打楽器 | `duty`、`square_volume`、`noise_volume`、`noise_rate`、`noise_type`（`normal`、`short`） |
| `wavetable` | 三角波の低音、丸い持続音 | `wave`（-128〜127の整数を16、32、64、128個） |
| `additive` | オルガン、笛 | `harmonics`（`ratio`、`level`、`decay`）、`brightness` |
| `opl2` | 鐘、弦、木琴、ドラム | `operators` 2個。`algorithm` 0 は 1→2 の変調 |
| `opl3` | 歪んだ音、鋭い音 | `operators` 2個か4個。`wave` 0〜7（6 は矩形波、7 は鋭い波形） |
| `opn` | 金管、低音、主旋律 | `operators` 4個。`algorithm` 0〜7 |
| `dx7` | 電子ピアノ、澄んだ鐘 | `operators` 6個。`algorithm` 1〜32 |
| `pcm` | 録音した音 | WAV が必要。`rsm import-sample` で取り込む |

FM の `opn` は、次の接続から始めると扱いやすい。ほかの接続は `rsm info opn`、`rsm info dx7` などで確かめる。

| `algorithm` | 接続 | 向いている音 |
| --- | --- | --- |
| 2 | 2→3、1+3→4。音として出るのは 4 | 低音、歪んだ音 |
| 4 | 1→2、3→4。音として出るのは 2 と 4 | 旋律、金管、和音 |
| 7 | 変調なし。4つとも音として出る | オルガン |

## 確かめる

AI は音を聴けないため、`rsm analyze` の数値で確かめる。

| 値 | 見ること |
| --- | --- |
| `pitch_note` | 音高のあるトーンで、指定した音高と一致するか。オクターブが違うときは `ratio` か倍音の強さを直す |
| `level_db` | 持続音が途中で急に下がっていないか。打楽器がすぐに消えているか |
| `brightness_hz` | 直す前より大きければ明るく、小さければ暗い。トーンどうしの優劣には使わない |
| `clipping` | `false` か |

- `pitch_note` が `null` になるのは、ノイズ、短い音、低く濁った音では正常である。
- 区間は1秒ごとにあり、長さは0.6秒である。持続音の変化を細かく見るときは `--sections 92` にする（1トーンが4行）。
- 登録後は `rmm import-tone` の `level_db` を比べ、トラックの `volume` で音量を揃える。下げたい量が d dB なら、`volume` を `10^(-d/40)` にする。6 dB なら 0.71、12 dB なら 0.5。

最後に `rsm gui 曲名.rsm.json` か `rmm gui 曲名.rmm.json` で画面を開き、人間に試聴してもらう。

## 間違えやすい点

- **FM の音量変化は、オペレーターごとの `envelope` に書く。** トーンの直下に `envelope` は書けない。`dx7` だけは `times` と `levels` の4段階で書く。
- **FM の変調側は、`level` を省くと0になる。** 省いたままでは正弦波になる。
- **`detune` で厚みを出すときは、片方を弱くする。** 同じ強さで2つ重ねると、打ち消し合って音量が大きくうねる。0.8 と 0.4 程度にする。
- **`operators` は必要な個数をすべて書く。** 初期値のままのものは `{}` と書く。
- **区間に書いた値は書き出されない。** 音色全体、チャンネル、区間の音量や変化曲線も同じである。トーンに残す値は `tones` の中に書く。
- **`volume` を上げて音量を揃えない。** トーンの `volume` は最大の1が初期値である。大きい側のトーンをトラックで下げる。
- **打楽器は、音高によって音が変わるものと変わらないものがある。** `kick`、`tom`、`snare` は音高で変わる。`hat_closed`、`hat_open`、`crash` は変わらない。
- **既存ファイルへの書き出しはエラーになる。** 作り直してよい場合だけ `--force` を付ける。
- **保存先のフォルダは自動では作られない。**

## エラーが出たとき

結果は常に JSON で返る。`ok` が `false` なら、`errors` の `path`（場所）、`allowed`（許容範囲）、`suggestion`（似た項目名）に従って直す。失敗したコマンドは何も保存しない。

| 終了コード | 対応 |
| --- | --- |
| 1、2 | 設定か引数を直す |
| 3 | 保存先、同名のファイル、フォルダの有無を確かめる |
| 4 | `setup.bat` が必要なことを利用者に伝える |
| 5 | 利用者に報告する |

## さらに調べる

| 知りたいこと | 見る場所 |
| --- | --- |
| 音源のすべての項目と範囲、接続方法 | `rsm info <音源>`（`psg`、`opl2`、`opl3`、`opn`、`dx7`、`wavetable`、`additive`、`pcm`） |
| `edit` のすべての操作 | `rsm info operations` |
| PCM の取り込み | [コマンド仕様](05-Commands.md#pcm-の取り込み) |
| 書き出す JSON の形式 | [トーン JSON の形式](08-ToneFormat.md) |
