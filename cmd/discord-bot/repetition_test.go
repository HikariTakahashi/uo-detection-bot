package main

import (
	"fmt"
	"strings"
	"testing"
)

func TestRepetitionCountBoundaries(t *testing.T) {
	words := []string{"uo", "うお", "どわー", "ワオ", "うぉ"}
	for text, want := range map[string]uint64{
		"uouo": 2, "uououo": 3, "うおうお": 2, "uoＵＯウオ": 3,
		"うぉうぉ": 2, "うぉ うぉ": 2, "うぉ　うぉ": 2, "uo uo": 2,
		"うお うぉuo": 3, "うおうぉuo": 3, "うぉ 　うぉ": 2, "ウォ うぉ": 2,
		"ワオワオ": 2, "どわー　どわーどわー": 3,
		"uoどわー": 2, "uououow": 3, "uow、uow": 2, "うぉ？うぉ": 2, "uouo！": 2,
		"uo\nuo": 2, " uouo": 2, "uouo\n": 2, "うぉうぉ ": 2, "うぉうぉ　": 2, "　うぉうぉ": 2,
		"うぉ\tうぉ": 2, "うぉ\rうぉ": 2, "うぉ\u00a0うぉ": 2, "うぉ\u2003うぉ": 2,
		"うぉ うぉ ありがとう": 2, "uouo https://example.com": 2, "uo「説明」uo": 2,
		"うおすごいうお": 2, "うお すごい うお": 2, "うおうお すごい うおうお": 4,
		"冒頭うお、すごいどわー！末尾": 2, "うお\nすごい\nうお": 2,
		strings.Repeat("uo", 1000): 1000,
	} {
		if got := repetitionCount(text, words); got != want {
			t.Errorf("%q: counted %d words, want %d", text, got, want)
		}
	}
	for _, text := range []string{
		"", "uo", "うお", "uou", "uouou", "duououo", "uououox", "uoworld uoworld",
		"♓♓", "♓️♓️", "ｳｵｳｵ", "uuoo", "うぉ", "うぉ ", "うぉ　", "　うぉ",
		"u o uo", "u　o uo", "う ぉうぉ", "うぉ　う", "うぉ ありがとう",
		"「うぉ うぉ」", "`うぉ うぉ`", "> うぉ うぉ",
		"uouoは入力例", "「uouo」", "`uouo`", "> uouo", "https://example.com/uouo",
		"uo\u200buo", "duo uox", "id_uo uo_id", "うお座 うお", "うおの意味 うお",
	} {
		if repetitionCount(text, words) != 0 {
			t.Errorf("unexpected candidate %q", text)
		}
	}
	for _, text := range []string{"uouo", "uoうお", "うぉうぉ", "うお うぉ", "うぉ うぉ"} {
		if repetitionCount(text, []string{"うお"}) != 0 {
			t.Errorf("accepted unconfigured form %q", text)
		}
	}
	if repetitionCount("ＵＯuo", []string{"ＵＯ"}) != 2 {
		t.Fatal("configured normalized form not recognized")
	}
	if repetitionCount("うぉ ウォ", []string{"ウォ"}) != 2 || repetitionCount("うおうお", []string{"うぉ"}) != 0 {
		t.Fatal("small kana must remain a distinct configured form")
	}
}

func TestEveryConfiguredWordRepeats(t *testing.T) {
	config, err := loadDetectionConfig("../../detection.config.example.json")
	if err != nil || len(config.Words) == 0 {
		t.Fatalf("load example vocabulary: %v", err)
	}
	for _, word := range config.Words {
		for _, text := range []string{
			strings.Repeat(word, 3), word + " " + word + "　" + word + "！？",
			" \n" + word + "䲜どわー\n", word + "すごい" + word + "　うお",
		} {
			if got := fixedView(text, config.Words).LiteralUnits; got != 3 {
				t.Errorf("%q: counted %d words, want 3", text, got)
			}
		}
	}
}

func TestCustomWordRepetition(t *testing.T) {
	words := []string{"䲜䲜", "䲜", "ウォ", "ウォッ", "追加した語", "うお", "どわー"}
	for text, want := range map[string]uint64{
		"䲜䲜䲜": 3, "䲜䲜䲜䲜": 4, "ウォッウォッ": 2, "追加した語 追加した語": 2,
		"䲜": 0, "未登録未登録": 0, "うお䲜どわー": 3, "䲜 うお": 2, "ウォッウォ": 2,
		"䲜䲜の意味": 0, "「䲜䲜」": 0, " 䲜䲜": 2, "䲜䲜　": 2, "䲜\n䲜": 2, "䲜\t䲜": 2,
		strings.Repeat("䲜", 2000): 2000,
	} {
		if got := repetitionCount(text, words); got != want {
			t.Errorf("%.40q: counted %d words, want %d", text, got, want)
		}
	}
}

func TestPiscesRepetitionBoundaries(t *testing.T) {
	for _, word := range []string{"♓", "♓️"} {
		words := []string{word, "uo"}
		for text, want := range map[string]uint64{
			"♓♓": 2, "♓️♓️": 2, "♓♓️♓": 3, "♓️ ♓　♓️": 3,
			"♓": 0, "♓️": 0, "♓uo": 2, "uo♓️": 2, "♓️ ♓ ♓️ ": 3,
			"♓️♓️の意味": 0, "「♓️♓️」": 0, "`♓️♓️`": 0, "> ♓️♓️": 0,
			"https://example.com/♓️♓️": 0, "♓️♓️ https://example.com": 2,
			" ♓️♓️": 2, "♓️♓️　": 2, "♓️\t♓️": 2, "♓️\n♓️": 2,
			"♓\uFE0E♓": 0, "♓️\uFE0F♓": 0, "♓ \uFE0F♓": 0,
		} {
			if got := repetitionCount(text, words); got != want {
				t.Errorf("with %q registered, %q counted %d words, want %d", word, text, got, want)
			}
		}
	}
}

func TestRepetitionExcludesNonAuthoredWords(t *testing.T) {
	config, err := loadDetectionConfig("../../detection.config.example.json")
	if err != nil {
		t.Fatal(err)
	}
	for _, word := range strings.Fields(excludedWordList) {
		if got := repetitionCount(word+"と䲜", config.Words); got != 0 {
			t.Errorf("excluded word %q triggered an automatic count", word)
		}
		if got := repetitionCount("うお、"+word+"と䲜", config.Words); got != 2 {
			t.Errorf("expected only two hits outside %q, got %d", word, got)
		}
	}
	for text, want := range map[string]uint64{
		"うお座とウォッカ、ドワーフ、ワオキツネザル": 0,
		"うお座でうお、ウォッカでどわー":       2,
		"うお『うお䲜どわー』どわー":         2,
		"「うおすごいうお」":             0, "“うおうお”": 0, "＂うおうお＂": 0,
		"`うおすごいうお`": 0, "```\nうお䲜どわー\n```": 0,
		"> うおすごいうお\nどわー": 0, ">>> うお\nどわー": 0,
		"うお\n> うおうお\n䲜": 2, "https://example.com/うお䲜 うお": 0,
		"うお https://example.com/うお 䲜": 2, "うお https://example.com/䲜　どわー": 2,
		"うおの意味とどわーの使い方": 0, "うおうおという表記": 0,
		"ウォッすごいウォッ": 2, "ウォッすごい": 0,
		"うおって何？ どわー": 0, "うおすごい": 0,
		"䲜と䲜、うお座の話": 2, "uo_somethingとmyuo": 0,
	} {
		if got := fixedView(text, config.Words).LiteralUnits; got != want {
			t.Errorf("%q: counted %d words, want %d", text, got, want)
		}
	}
}

func TestRepetitionAddsEveryWordAndRepliesOnce(t *testing.T) {
	for text, increment := range map[string]uint64{
		"うおうお": 2, "uououo": 3, "uoうお": 2, "うおうおうおうお": 4,
		"うお䲜どわー": 3, "うおすごいうお": 2, "\n うおうお すごい うおうお\n": 4,
		"うぉうぉ": 2, "うぉ うぉ": 2, "うぉ　うぉ": 2, "䲜䲜䲜": 3, "どわー どわー！？": 2,
	} {
		t.Run(text, func(t *testing.T) {
			d := testDetector(t)
			d.words["uo"] = true
			d.words["うぉ"] = true
			d.words["䲜"] = true
			d.words["うおうお"] = true // A full match must not hide its component words.
			d.counts[testUser] = 7
			s := testShadow(t)
			s.detector = d
			s.words = append(s.words, "uo")
			sends := &fakeMessages{}
			m := testMessage(text)
			if err := d.handleIncoming(sends, s, m); err != nil {
				t.Fatal(err)
			}
			want := 7 + increment
			if len(sends.messages) != 1 || d.counts[testUser] != want {
				t.Fatal("wrong reply count or total", len(sends.messages), d.counts)
			}
			wantReply := fmt.Sprintf("冷笑を%d回検知しました！\n<@%s>さんの%d回目の冷笑です！", increment, testUser, want)
			if got := sends.messages[0].Content; got != wantReply {
				t.Fatalf("reply = %q, want %q", got, wantReply)
			}
			if counts, err := loadCounts(d.statePath); err != nil || counts[testUser] != want {
				t.Fatalf("wrong persisted total: %v, %v", counts, err)
			}
			if len(s.jobs) != 0 || len(s.laughter) != 0 || len(s.store.records) != 0 {
				t.Fatal("repetition was also collected as a shadow record")
			}
		})
	}
}

func TestRepetitionObeysNormalDetectionScope(t *testing.T) {
	for _, kind := range []string{"outside_channel", "bot", "webhook", "dm"} {
		t.Run(kind, func(t *testing.T) {
			d := testDetector(t)
			d.words["uo"] = true
			m := testMessage("うおうお")
			switch kind {
			case "outside_channel":
				m.ChannelID = testUser2
			case "bot":
				m.Author.Bot = true
			case "webhook":
				m.WebhookID = testUser
			case "dm":
				m.GuildID = ""
			}
			sends := &fakeMessages{}
			if err := d.handleMessage(sends, m); err != nil {
				t.Fatal(err)
			}
			if len(sends.messages) != 0 || len(d.counts) != 0 {
				t.Fatal("repetition bypassed normal scope", kind)
			}
		})
	}
}
