package models

import "testing"

func TestNormalizeNumSpeakers(t *testing.T) {
	tests := []struct {
		name    string
		input   string
		diarize bool
		want    int
		wantErr bool
	}{
		{name: "empty means automatic", input: "", diarize: true, want: 0},
		{name: "empty without diarize", input: "", diarize: false, want: 0},
		{name: "whitespace means automatic", input: "  ", diarize: true, want: 0},
		{name: "two speakers", input: "2", diarize: true, want: 2},
		{name: "more than eight", input: " 12 ", diarize: true, want: 12},
		{name: "zero rejected", input: "0", diarize: true, wantErr: true},
		{name: "negative rejected", input: "-1", diarize: true, wantErr: true},
		{name: "text rejected", input: "abc", diarize: true, wantErr: true},
		{name: "decimal rejected", input: "2.5", diarize: true, wantErr: true},
		{name: "number without diarize rejected", input: "2", diarize: false, wantErr: true},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := NormalizeNumSpeakers(tc.input, tc.diarize)
			if tc.wantErr {
				if err == nil {
					t.Fatalf("NormalizeNumSpeakers(%q, %v) error = nil; want error", tc.input, tc.diarize)
				}
				return
			}
			if err != nil {
				t.Fatalf("NormalizeNumSpeakers(%q, %v) unexpected error: %v", tc.input, tc.diarize, err)
			}
			if got != tc.want {
				t.Errorf("NormalizeNumSpeakers(%q, %v) = %d; want %d", tc.input, tc.diarize, got, tc.want)
			}
		})
	}
}
