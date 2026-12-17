package models

import (
	"fmt"
	"strconv"
	"strings"
)

// NormalizeNumSpeakers validates the number of speakers of an audio upload.
// An empty value means the diarizer finds the number itself (0). A number must
// be a whole number of at least 1 and only makes sense with diarize.
func NormalizeNumSpeakers(numSpeakers string, diarize bool) (int, error) {
	trimmed := strings.TrimSpace(numSpeakers)
	if trimmed == "" {
		return 0, nil
	}
	n, err := strconv.Atoi(trimmed)
	if err != nil || n < 1 {
		return 0, fmt.Errorf("invalid num_speakers %q (use a whole number of at least 1)", numSpeakers)
	}
	if !diarize {
		return 0, fmt.Errorf("num_speakers needs diarize=true")
	}
	return n, nil
}
