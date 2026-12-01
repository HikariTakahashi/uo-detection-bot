package main

// repetitionCount counts configured uo/うお/うぉ forms or a sequence of
// Pisces symbols. Either spelling of ♓ enables both presentations in a
// Pisces sequence. Case, width and kana use the shadow normalization.
// Only spaces between complete words are allowed. Keep leading/trailing space,
// quotes and prose significant rather than stripping them into a reaction.
func repetitionCount(text string, words []string) uint64 {
	runes := []rune(shadowNormalize(text))
	if len(runes) < 2 || (len(runes) < 4 && runes[0] != '♓') {
		return 0
	}
	piscesOnly := runes[0] == '♓'
	allowed := make(map[string]bool)
	for _, word := range words {
		switch word := shadowNormalize(word); word {
		case "uo", "うお", "うぉ":
			allowed[word] = true
		case "♓", "♓\uFE0F":
			allowed["♓"] = true
		}
	}
	if piscesOnly && !allowed["♓"] {
		return 0
	}
	var count uint64
	for i := 0; i < len(runes); {
		if piscesOnly {
			if runes[i] != '♓' {
				return 0
			}
			i++
			if i < len(runes) && runes[i] == '\uFE0F' {
				i++
			}
		} else {
			if i+2 > len(runes) || !allowed[string(runes[i:i+2])] {
				return 0
			}
			i += 2
		}
		count++
		if i == len(runes) {
			break
		}
		for i < len(runes) && (runes[i] == ' ' || runes[i] == '\u3000') {
			i++
		}
		if i == len(runes) {
			return 0
		}
	}
	if count < 2 {
		return 0
	}
	return count
}
