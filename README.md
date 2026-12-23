# Compl Sans JP Condensed

和文の字幅を全角の80%にした長体ゴシックです。全角20字分の幅に、同じ文字サイズで和文が25字入ります。英数字には、もともと幅の狭い書体として設計された IBM Plex Sans Condensed を使っています。

![和文と欧文を組み合わせた見本。Thin から Bold までの8ウェイト](specimen.png)

## ダウンロード

[最新リリース](https://github.com/kawaokaakiraka/compl-sans-jp-condensed/releases/latest)から、名前が「ComplSansJP-Condensed」で始まる ZIP をダウンロードしてください。展開後、fonts フォルダーの TTF をインストールすると、アプリで「Compl Sans JP Condensed」を選べます。

Thin、ExtraLight、Light、Regular、Text、Medium、SemiBold、Bold の8ウェイトがあります。アプリによっては太さごとに別の書体として表示されます。

## 字形について

IBM Plex Sans JP の和文を横に縮め、細くなった縦画をウェイトごとに補正しています。ラテン・ギリシャ・キリル文字には IBM Plex Sans Condensed を使い、和文にない漢字を IBM Plex Sans SC から補いました。共通の漢字は日本語の字形を優先します。

字形は自動で変換しています。ヒンティングを除いているため、小さなサイズでは線がつぶれることがあります。

## 謝辞

プログラムによる長体化と、ブラウザで字形を見ながら調整する仕組みは、[Glow Sans（ヒカリ角ゴ）](https://github.com/welai/glow-sans) をお手本にしました。  
書体とその制作手法を公開してくださった Celestial Phineas さんと、開発に携わった皆さんに深く感謝します。

## 出典とライセンス

[IBM Plex](https://github.com/IBM/plex) をもとにした非公式の派生書体です。

フォントは [SIL Open Font License 1.1](OFL.txt) で配布します。Python スクリプトには [MIT License](LICENSE-CODE) も適用されます。

[ビルドツールの使い方](BUILD.md) · [クレジット](NOTICE)
