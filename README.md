# Simlibas Studio

[![Release](https://img.shields.io/github/v/release/simlibas/simlibas-studio?label=release)](https://github.com/simlibas/simlibas-studio/releases/latest)
![Free](https://img.shields.io/badge/price-free-2ea44f)
![Claude skill](https://img.shields.io/badge/Claude-skill-d97757)
![Runs locally](https://img.shields.io/badge/runs-on%20your%20computer-555)

**Make the film you already shot.** By Ayşe İpek. A free skill for Claude that turns a folder of raw footage into a first cut, with colour, sound and subtitles. You finish it yourself. **[Türkçe aşağıda ↓](#türkçe)**

![Simlibas Studio](assets/cover.jpg)

## Why I made it

I'm a filmmaker in Istanbul and I film all the time. Villages, people at work, trips, small things on the street. Then I come home, copy it all to a hard drive, open the folder and see a hundred files called DSCF-something. I have ideas, but I don't know where to begin. So the folder gets closed, and some of my footage has been waiting like that for years.

I made this skill because of those folders. At first it only wrote down what was in each clip. Then I used it on real edits, and every time something slowed me down I added it. Shaky shots, so it learned to steady them. Interviews full of "eee", so it learned to cut those without touching the sentence. Talking heads that went on too long, so it learned to lay B-roll on top.

Now it takes me from a messy folder to a first cut, and I do the part I love.

## What it does

| | What you can ask |
|---|---|
| Sort | "Log my footage", "which clips are usable?", "what is missing for the story?" |
| Rough cut | "Pick the best moments and make me a 3-minute film" |
| Interviews | cut the ums, long pauses and the interviewer's questions, lay B-roll on a second track |
| Repair | steady handheld shots, clean noisy speech |
| Colour | F-Log and F-Log2 conversion, matching between clips, 15 looks, match to a reference photo, `.cube` export |
| Subtitles | write them from speech, translate them |
| Vertical | a 9:16 version that keeps the person in frame |

You finish it in Premiere, DaVinci Resolve or Final Cut. For CapCut there is an experimental project export, or numbered clips.

![Cuts the uhs and the pauses](assets/uhs.jpg)
![15 looks](assets/looks.jpg)
![Vertical cuts](assets/vertical.jpg)

*These pictures are from the short film I made for the skill. The animated shots and voices in it were generated with AI. They are illustrations, not screenshots.*

## Install

**Claude:** download **[simlibas-studio.skill](https://github.com/simlibas/simlibas-studio/releases/latest/download/simlibas-studio.skill)** and add it in Claude's Skills settings. Then tell Claude where your footage is.

**Claude Code:** copy `skills/simlibas-studio` into `~/.claude/skills/`.

**You need:** Python 3.10 or newer and ffmpeg. No GPU. On first use it checks your computer, tells you what is missing and asks before it installs or downloads anything. The core models are about 2.7 MB. Subtitles need a Whisper model, from 150 MB to 3.1 GB, your choice.

Working on your own computer is best for big folders. If you upload to a cloud session, use small proxies.

## Your footage and privacy

- Your original files are never moved, renamed or changed. Everything new goes to a `_footage_log` folder.
- The scripts run on your computer and don't upload your video.
- Your AI agent does see small preview frames, the measurements and the transcript. That is how it describes a shot and suggests an order. If a shoot is confidential, keep that in mind.

## What it can't do

- It gives you a rough cut. Rhythm, music and the final decisions are yours.
- It can't save a shot that is really out of focus, or speech buried under very loud noise.
- Long 4K HEVC folders are slow to scan, so it offers to make proxies first.

## Licence

Free to use, paid client work included. Please don't sell it or republish it as your own. The full text is in [LICENSE.md](LICENSE.md). Models and libraries keep their own licences, see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Simlibas Studio is an independent project by Ayşe İpek. It isn't connected to the makers of the editing apps mentioned here.

Made by **Ayşe İpek**, filmmaker, Istanbul · [Portfolio](https://ayseipekfilm.netlify.app/) · [Instagram @simlibas](https://www.instagram.com/simlibas/) · [Retouch Studio](https://github.com/simlibas/retouch-studio)

---

## Türkçe

**Zaten çektiğin filmi yap.** Ham görüntü dolu bir klasörü, üstünde çalışmaya devam edebileceğin bir kaba kurguya çeviren ücretsiz Claude skill'i.

### Neden yaptım

İstanbul'da yaşayan bir film yapımcısıyım ve sürekli çekim yapıyorum. Köyler, çalışan insanlar, geziler, sokakta küçük şeyler. Eve gelip hepsini diske atıyorum, klasörü açıyorum, karşımda DSCF diye başlayan yüz tane dosya. Aklımda fikirler var ama nereden başlayacağımı bilmiyorum. Klasörü kapatıyorum. Bazı görüntülerim yıllardır öyle bekliyor.

Bu skill o klasörler yüzünden çıktı. İlk hâli sadece hangi klipte ne olduğunu yazıyordu. Sonra gerçek işlerde kullandım, beni yavaşlatan ne varsa ekledim: titreyen planları sabitleme, "eee"leri cümleye dokunmadan kesme, uzayan röportajların üstüne görüntü döşeme.

### Neler yapar

- Kliplere bakar, net ve sağlam anları seçer, neyin eksik olduğunu söyler
- İstediğin uzunlukta kaba kurgu hazırlar (Premiere, DaVinci Resolve, Final Cut, deneysel olarak CapCut)
- "Eee"leri, uzun duraksamaları ve röportajcının sorularını keser, üstüne B-roll koyar
- Titreyen planları sabitler, konuşmayı temizler
- F-Log çevirir, renkleri eşitler, 15 hazır görünüm sunar, `.cube` LUT verir
- Altyazı yazar ve çevirir, dikey sürüm hazırlar

### Kurulum

**[simlibas-studio.skill](https://github.com/simlibas/simlibas-studio/releases/latest/download/simlibas-studio.skill)** dosyasını indir, Claude'un Skills ayarlarından ekle, sonra görüntülerinin nerede olduğunu söyle. Python 3.10+ ve ffmpeg gerekir. Eksik bir şey varsa söyler, indirmeden önce sorar.

### Görüntülerin ve gizlilik

Orijinal dosyalarına dokunmaz. Videoların bilgisayarında işlenir, script'ler onları bir yere yüklemez. Yapay zekâ asistanın küçük önizleme karelerini, ölçümleri ve konuşma metnini görür. Gizli bir çekimse bunu aklında tut.

### Lisans

Ücretsiz, müşteri işlerinde de kullanabilirsin. Lütfen satma ve kendi işin gibi yayınlama. Buradaki görseller skill için yaptığım kısa filmden, canlandırmaları ve sesleri yapay zekâyla üretildi.
