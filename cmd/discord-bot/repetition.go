package main

import (
	_ "embed"
	"regexp"
	"strings"
	"unicode"
	"unicode/utf8"
)

// Keep the standalone detector and the restoration helper independent of Python.
//
//go:generate python3 -B ../../scripts/export-excluded-words.py
//go:embed excluded_words.txt
var excludedWordList string

var excludedWords = func() *regexp.Regexp {
	words := strings.Fields(excludedWordList)
	for i, word := range words {
		words[i] = regexp.QuoteMeta(word)
	}
	re := regexp.MustCompile(strings.Join(words, "|"))
	re.Longest()
	return re
}()

// As in Laya's authored(), mask quoted text, code, links and excluded spellings
// before folding kana. Leave a separator so masking cannot create a new word.
var reactionLiteral = regexp.MustCompile(
	`(?m)^[ \t]*>>>[ \t]+(?s:.*)|^[ \t]*>[ \t]+[^\n]*|` +
		"```(?s:.*?)(?:```|\\z)|``[^\\n]*?``|`[^`\\n]*`|" +
		`「[^」]*」|『[^』]*』|“[^”]*”|‘[^’]*’|"[^"\n]*"|＂[^＂\n]*＂`)

var reactionExplanation = regexp.MustCompile(
	`^[\s　]*(?:の[\s　]*)?(?:(?:という|って)[\s　]*)?(?:` +
		`意味|用法|使い方|書き方|表記|定義|読み方|単語|文字列|言葉|ふれーず|元ねた|由来|` +
		`(?:と|って)[\s　]*(?:書い[てた]|言っ[てた]|入力|投稿|表記|発言|引用)|` +
		`(?:って|とは)[\s　]*(?:何|なに|どういう意味)|(?:を|について)[\s　]*説明|` +
		`[ぁ-ん]{1,3}と表記され|[はがもと][\s　]*(?:検知|判定|かうんと|分類|入力例))`)

func normalizeReaction(text string) string {
	return strings.ReplaceAll(shadowNormalize(text), "♓\uFE0F", "♓")
}

func validReactionEnd(word, rest string) bool {
	last, _ := utf8.DecodeLastRuneInString(word)
	if last == '♓' {
		// A valid emoji selector has already been consumed by normalizeReaction.
		r, _ := utf8.DecodeRuneInString(strings.TrimLeftFunc(rest, unicode.IsSpace))
		if r == '\uFE0E' || r == '\uFE0F' {
			return false
		}
	}
	// Match the AI candidate boundary: laughter may follow "uo", but "uo"
	// embedded in an identifier such as "uoworld" is not a reaction.
	after, _ := utf8.DecodeRuneInString(strings.TrimLeft(rest, "w"))
	return !unicode.Is(unicode.Cf, after) && !(wordCharacter(last) && wordCharacter(after))
}

// A run contains adjacent words. Prefer complete coverage, then the largest
// count: ウォッ is one word, but a configured うおうお can still be two.
type reactionRun struct {
	end   int
	units int
}

func repetitionCount(text string, words []string) uint64 {
	if len(text) < 2 || utf8.RuneCountInString(text) > transformedMaxRunes {
		return 0
	}
	text = shadowURL.ReplaceAllString(text, "\x00")
	text = reactionLiteral.ReplaceAllString(text, "\x00")
	text = normalizeReaction(excludedWords.ReplaceAllString(text, "\x00"))

	byFirst := make(map[rune][]string)
	for _, word := range words {
		word = normalizeReaction(word)
		if word != "" && strings.Contains(text, word) {
			first, _ := utf8.DecodeRuneInString(word)
			byFirst[first] = append(byFirst[first], word)
		}
	}
	if len(byFirst) == 0 {
		return 0
	}

	// Compute each suffix once, even when many configured words overlap.
	// Latin identifier boundaries apply to the outside of a run, not between
	// its members (uouo is valid, but myuouo_id is not).
	runs := make([]reactionRun, len(text)+1)
	for i := len(text); i > 0; {
		first, size := utf8.DecodeLastRuneInString(text[:i])
		i -= size
		for _, word := range byFirst[first] {
			if !strings.HasPrefix(text[i:], word) {
				continue
			}
			end := i + len(word)
			run := reactionRun{end, 1}
			if next := runs[end]; next.units > 0 {
				run = reactionRun{next.end, 1 + next.units}
			} else if !validReactionEnd(word, text[end:]) {
				continue
			}
			if run.end > runs[i].end || run.end == runs[i].end && run.units > runs[i].units {
				runs[i] = run
			}
		}
	}

	var count uint64
	end := 0
	for i, first := range text {
		run := runs[i]
		if i < end || run.units == 0 {
			continue
		}
		before, _ := utf8.DecodeLastRuneInString(text[:i])
		if wordCharacter(first) && wordCharacter(before) {
			continue
		}
		end = run.end
		if !reactionExplanation.MatchString(strings.TrimLeft(text[end:], "w")) {
			count += uint64(run.units)
		}
	}
	if count < 2 {
		return 0
	}
	return count
}
