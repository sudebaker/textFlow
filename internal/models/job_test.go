package models

import (
	"encoding/json"
	"reflect"
	"testing"
)

func TestJobMessagePipelineVersionRoundTrip(t *testing.T) {
	in := JobMessage{
		JobID:           "job-1",
		PipelineVersion: "v1",
	}
	data, err := json.Marshal(in)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	var out JobMessage
	if err := json.Unmarshal(data, &out); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}
	if out.PipelineVersion != "v1" {
		t.Fatalf("expected pipeline_version=v1, got %q", out.PipelineVersion)
	}
}

func TestJobMessagePipelineVersionOmittedWhenEmpty(t *testing.T) {
	in := JobMessage{JobID: "job-2"}
	data, err := json.Marshal(in)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	if string(data) != `{"job_id":"job-2"}` {
		t.Fatalf("expected omitempty job_id only, got %s", data)
	}
}

func TestJobMessageLanguageSerializes(t *testing.T) {
	data, err := json.Marshal(JobMessage{JobID: "job-3", Language: "ru"})
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	if string(data) != `{"job_id":"job-3","language":"ru"}` {
		t.Fatalf("expected language in the message, got %s", data)
	}
}

func TestJobMessageNumSpeakersSerializes(t *testing.T) {
	data, err := json.Marshal(JobMessage{JobID: "job-4", Diarize: true, NumSpeakers: 12})
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	if string(data) != `{"job_id":"job-4","diarize":true,"num_speakers":12}` {
		t.Fatalf("expected num_speakers in the message, got %s", data)
	}

	data, err = json.Marshal(JobMessage{JobID: "job-5", Diarize: true})
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	if string(data) != `{"job_id":"job-5","diarize":true}` {
		t.Fatalf("expected no num_speakers without a number, got %s", data)
	}
}

func TestJobResultsMediaFieldsSerialize(t *testing.T) {
	desc := "a cat sitting on a mat"
	in := JobResults{
		JobID:            "job-1",
		Status:           "completed",
		ImageOcrText:     "TOTAL 42,00 EUR",
		ImageDescription: &desc,
		MetadataImage:    &ImageMetadata{Language: "es", Description: desc, Confidence: 0.9},
		MetadataAudio: &AudioMetadata{
			Language:        "en",
			DurationSeconds: 12.5,
			HasDiarization:  true,
			SegmentCount:    2,
		},
		AudioSegments: []AudioSegment{
			{Start: 0, End: 5, Text: "hello", Speaker: "SPEAKER_00"},
			{Start: 5, End: 12.5, Text: "world"},
		},
	}

	data, err := json.Marshal(in)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	var out map[string]any
	if err := json.Unmarshal(data, &out); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}
	for _, key := range []string{
		"image_ocr_text", "image_description", "metadata_image", "metadata_audio", "audio_segments",
	} {
		if _, ok := out[key]; !ok {
			t.Errorf("missing key %q in %s", key, data)
		}
	}
	if out["image_description"] != desc {
		t.Errorf("expected image_description %q, got %v", desc, out["image_description"])
	}
	if _, ok := out["schema_version"]; ok {
		t.Errorf("schema_version must be removed from JobResults: %s", data)
	}
}

func TestJobResultsImageDescriptionNullWhenNotRequested(t *testing.T) {
	in := JobResults{JobID: "job-2", Status: "completed", ImageOcrText: "text only"}
	data, err := json.Marshal(in)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	var out map[string]any
	if err := json.Unmarshal(data, &out); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}
	value, ok := out["image_description"]
	if !ok {
		t.Fatalf("image_description must be present as null (not omitted): %s", data)
	}
	if value != nil {
		t.Errorf("expected null image_description, got %v", value)
	}
}

func TestJobResultsOmitsAbsentMediaFields(t *testing.T) {
	in := JobResults{JobID: "job-3", Status: "completed", Text: "document text"}
	data, err := json.Marshal(in)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	var out map[string]any
	if err := json.Unmarshal(data, &out); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}
	for _, key := range []string{
		"image_ocr_text", "metadata_image", "metadata_audio", "audio_segments",
	} {
		if _, ok := out[key]; ok {
			t.Errorf("expected %q omitted for a document result: %s", key, data)
		}
	}
}

func TestJobResultsMediaRoundTrip(t *testing.T) {
	desc := "una factura escaneada"
	in := JobResults{
		JobID:            "job-4",
		Status:           "completed",
		ImageOcrText:     "FACTURA 2026-001",
		ImageDescription: &desc,
		AudioSegments:    []AudioSegment{{Start: 0, End: 1.5, Text: "hola"}},
	}
	data, err := json.Marshal(in)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	var out JobResults
	if err := json.Unmarshal(data, &out); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}
	if out.ImageOcrText != in.ImageOcrText {
		t.Errorf("image_ocr_text round trip: got %q", out.ImageOcrText)
	}
	if out.ImageDescription == nil || *out.ImageDescription != desc {
		t.Errorf("image_description round trip: got %v", out.ImageDescription)
	}
	if len(out.AudioSegments) != 1 || out.AudioSegments[0].Text != "hola" {
		t.Errorf("audio_segments round trip: got %+v", out.AudioSegments)
	}
}

func TestJobResultsAudioRoundTrip(t *testing.T) {
	cases := map[string]string{
		"diarized audio": `{
			"job_id": "job-5", "status": "completed", "created_at": "1", "completed_at": "2",
			"text": "Muy bien. Buenas tardes", "image_description": null,
			"chunks": [{
				"chunk_id": "chunk_000", "text": "Muy bien. Buenas tardes", "start_offset": 0, "end_offset": 23,
				"token_count": 5, "start": 0, "end": 2.8, "speakers": ["int1", "int2"]
			}],
			"metadata_audio": {
				"language": "es", "duration_seconds": 3, "segment_count": 2,
				"asr_model": "faster-whisper-large-v3-turbo", "has_diarization": true,
				"diarization_model": "nemotron-3-diarization",
				"speakers": [
					{"id": "int1", "speech_seconds": 1.3, "turns": 1},
					{"id": "int2", "speech_seconds": 1.1, "turns": 1}
				]
			},
			"audio_segments": [
				{"start": 0, "end": 1.4, "start_offset": 0, "end_offset": 9, "speaker": "int1", "text": "Muy bien."},
				{"start": 1.7, "end": 2.8, "start_offset": 10, "end_offset": 23, "speaker": "int2", "text": "Buenas tardes"}
			]
		}`,
		"results written before times and offsets": `{
			"job_id": "job-6", "status": "completed", "created_at": "1", "completed_at": "2",
			"text": "hola", "image_description": null,
			"chunks": [{"chunk_id": "chunk_000", "text": "hola", "start_offset": 0, "end_offset": 4, "token_count": 1}],
			"metadata_audio": {"language": "es", "duration_seconds": 1.5, "segment_count": 1, "has_diarization": false},
			"audio_segments": [{"start": 0, "end": 1.5, "text": "hola"}]
		}`,
	}
	for name, written := range cases {
		t.Run(name, func(t *testing.T) {
			var results JobResults
			if err := json.Unmarshal([]byte(written), &results); err != nil {
				t.Fatalf("unmarshal: %v", err)
			}
			served, err := json.Marshal(results)
			if err != nil {
				t.Fatalf("marshal: %v", err)
			}
			var want, got map[string]any
			if err := json.Unmarshal([]byte(written), &want); err != nil {
				t.Fatalf("unmarshal written: %v", err)
			}
			if err := json.Unmarshal(served, &got); err != nil {
				t.Fatalf("unmarshal served: %v", err)
			}
			if !reflect.DeepEqual(got, want) {
				t.Errorf("served results differ from the written ones:\n got %s\nwant %s", served, written)
			}
		})
	}
}
