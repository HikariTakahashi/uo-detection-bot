package main

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/bwmarrin/discordgo"
)

func TestGenerationReviewMessagesAndDelivery(t *testing.T) {
	for _, tc := range []struct {
		name, message, state string
		code                 int
		users                []string
	}{
		{"existing", "**審査終了**\n<@" + reviewUser + ">さんのメッセージは冷笑ではありませんでした。\nCode: 1", "done", 1, []string{reviewUser}},
		{"unknown", "**審査終了**\n<@" + reviewUser + ">さんのメッセージは冷笑ではありませんでした。\nCode: 2", "done", 2, []string{reviewUser}},
		{"samples", "**審査終了**\n<@" + reviewUser + ">さんのメッセージは冷笑ではありませんでした。\nCode: 3", "done", 3, []string{reviewUser}},
		{"duplicate", "**審査継続**\n<@" + reviewUser + ">さんのメッセージは既に別のメッセージで審査中です！\nCode: 4", "waiting", 4, []string{reviewUser}},
		{"limit", "**審査継続**\n<@" + reviewUser + ">さんのメッセージは依頼上限に達したため、送信は保留中です。\n<@845282954636951583>、なんとかしろ！\nCode: 5", "waiting", 5, []string{reviewUser, productionApprover}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			a, f, out := reviewSetup(t)
			out.ReviewCode, out.Families = tc.code, []string{"example"}
			// Simulate a successful Discord delivery whose response was lost.
			f.failSend = true
			if a.process(context.Background(), f, reviewID, out.Release) == nil {
				t.Fatal("expected lost response")
			}
			f.failSend = false
			restarted, err := newAdaptive(filepath.Join(filepath.Dir(a.dir), "config.json"), a.dir, a.detector)
			if err != nil {
				t.Fatal(err)
			}
			restarted.botID, restarted.endpoint, restarted.generationVersion = a.botID, a.endpoint, "jobs-v1"
			runReview(t, restarted, f, out.Release)
			r := restarted.records[reviewID]
			if f.sends != 1 || f.replies[0].Content != tc.message || r.NoticeDirty || r.State != tc.state || r.Units != 0 || a.detector.counts[reviewUser] != 7 {
				t.Fatalf("delivery %d, state %s, notice %q", f.sends, r.State, r.Notice)
			}
			mentions := reviewMentions(r)
			if !slices.Equal(mentions.Users, tc.users) || mentions.RepliedUser || len(mentions.Parse) != 0 {
				t.Fatalf("mentions %+v", mentions)
			}
			restarted.generationVersion = "jobs-v2"
			runReview(t, restarted, f, out.Release)
			if f.sends != 1 {
				t.Fatal("same outcome was sent twice")
			}
		})
	}
}

func TestGenerationReviewTransitionsAndEditedClosure(t *testing.T) {
	a, f, out := reviewSetup(t)
	out.Families = []string{"example"}
	runReview(t, a, f, out.Release) // previous-format pending notice on disk
	generation := ""
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		switch req.URL.Path {
		case "/health":
			json.NewEncoder(w).Encode(map[string]string{"status": "ready", "release": out.Release, "generation": generation})
		case "/analyze":
			json.NewEncoder(w).Encode(out)
		default:
			http.NotFound(w, req)
		}
	}))
	defer server.Close()
	a.endpoint = server.URL
	for i, code := range []int{5, 4, 1} {
		generation += "x"
		if _, err := a.release(context.Background()); err != nil {
			t.Fatal(err)
		}
		out.ReviewCode = code
		runReview(t, a, f, out.Release)
		if f.sends != i+2 || f.replies[i+1].Content != generationMessage(code, reviewUser) {
			t.Fatal("missing transition", code)
		}
	}
	out.Release = strings.Repeat("b", 64)
	runReview(t, a, f, out.Release)
	if f.sends != 4 {
		t.Fatal("release reopened closed review")
	}
	f.source.Content = "うお"
	out.Revision, out.Unknown, out.ReviewCode, out.Label, out.Units = contentRevision(f.source), false, 0, "mockery", 1
	if err := a.edit(&discordgo.MessageUpdate{Message: f.source}); err != nil {
		t.Fatal(err)
	}
	runReview(t, a, f, out.Release)
	if f.sends != 5 || a.detector.counts[reviewUser] != 8 || a.records[reviewID].State != "done" {
		t.Fatal("edited post did not count once")
	}
}
