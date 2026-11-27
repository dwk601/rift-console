package reporting

import (
	"cmp"
	"context"
	"fmt"
	"slices"
	"strings"

	"github.com/jackc/pgx/v5"
)

type Role string

const (
	Top     Role = "top"
	Jungle  Role = "jungle"
	Mid     Role = "mid"
	Bot     Role = "bot"
	Support Role = "support"
)

type Frequency struct {
	N     int `json:"n"`
	Total int `json:"N"`
}

type RolePick struct {
	Role       Role      `json:"role"`
	ChampionID int       `json:"championId"`
	Picks      Frequency `json:"picks"`
	Wins       Frequency `json:"wins"`
}

type ChampionBan struct {
	ChampionID int       `json:"championId"`
	Bans       Frequency `json:"bans"`
}

type DraftStats struct {
	RolePicks []RolePick    `json:"rolePicks"`
	Bans      []ChampionBan `json:"bans"`
}

type Series struct {
	MatchID     string `json:"matchId"`
	TeamKey     string `json:"teamKey"`
	OpponentKey string `json:"opponentKey"`
	BestOf      int    `json:"bestOf"`
	GamesWon    int    `json:"gamesWon"`
	GamesLost   int    `json:"gamesLost"`
}

type SeriesRecord struct {
	TeamKey string `json:"teamKey"`
	Wins    int    `json:"wins"`
	Losses  int    `json:"losses"`
}

type LeagueReport struct {
	Cohort        Cohort           `json:"cohort"`
	Draft         DraftStats       `json:"draft"`
	Series        []Series         `json:"series"`
	SeriesRecords []SeriesRecord   `json:"seriesRecords"`
	Comparison    *PatchComparison `json:"comparison,omitempty"`
}

type LeagueRequest struct {
	Filters      Filters
	ComparePatch string
}

type draftFact struct {
	GameID, TeamKey string
	Side            Side
	Action          Action
	ChampionID      *int
	SourceRole      *string
	Won             bool
}

func (f draftFact) role() Role { return parseRole(f.SourceRole) }

func parseRole(source *string) Role {
	if source == nil {
		return ""
	}
	switch strings.ToLower(strings.TrimSpace(*source)) {
	case "jng", "jg", "jungle":
		return Jungle
	case "adc", "bot", "bottom":
		return Bot
	case "sup", "support":
		return Support
	case "top":
		return Top
	case "mid", "middle":
		return Mid
	}
	return ""
}

func readDraft(ctx context.Context, tx pgx.Tx, games []game) ([]draftFact, error) {
	if len(games) == 0 {
		return nil, nil
	}
	ids, sides := gameArgs(games)
	return selectRows[draftFact](ctx, tx, "draft evidence", sqlFile("draft"), ids, sides)
}

func (s *Service) League(ctx context.Context, req LeagueRequest) (LeagueReport, error) {
	if err := req.Filters.validate(); err != nil {
		return LeagueReport{}, err
	}
	if req.ComparePatch != "" && (req.Filters.Patch == "" || req.Filters.Patch == req.ComparePatch ||
		!canonicalPatch.MatchString(req.ComparePatch)) {
		return LeagueReport{}, fmt.Errorf("%w: patch comparison requires two distinct canonical patches", ErrInvalidFilter)
	}
	return readReport(ctx, s, func(tx pgx.Tx) (LeagueReport, error) {
		cohort, games, err := selectCohort(ctx, tx, req.Filters)
		if err != nil {
			return LeagueReport{}, err
		}
		facts, err := readDraft(ctx, tx, games)
		if err != nil {
			return LeagueReport{}, err
		}
		stats := summarizeDraft(facts)
		out := LeagueReport{Cohort: cohort, Draft: stats.report(), Series: []Series{}}
		if len(games) > 0 {
			ids, sides := gameArgs(games)
			out.Series, err = selectRows[Series](ctx, tx, "complete series", sqlFile("series"), ids, sides)
			if err != nil {
				return LeagueReport{}, err
			}
		}
		out.SeriesRecords = seriesRecords(out.Series)
		if req.ComparePatch != "" {
			prior := req.Filters
			prior.Patch = req.ComparePatch
			cohort, games, err := selectCohort(ctx, tx, prior)
			if err != nil {
				return LeagueReport{}, err
			}
			facts, err := readDraft(ctx, tx, games)
			if err != nil {
				return LeagueReport{}, err
			}
			out.Comparison = compareDraft(cohort, stats, summarizeDraft(facts))
		}
		return out, nil
	})
}

func seriesRecords(series []Series) []SeriesRecord {
	byTeam := make(map[string]SeriesRecord)
	for _, game := range series {
		r := byTeam[game.TeamKey]
		r.TeamKey = game.TeamKey
		if game.GamesWon > game.GamesLost {
			r.Wins++
		} else {
			r.Losses++
		}
		byTeam[game.TeamKey] = r
	}
	records := make([]SeriesRecord, 0, len(byTeam))
	for _, record := range byTeam {
		records = append(records, record)
	}
	slices.SortFunc(records, func(a, b SeriesRecord) int { return cmp.Compare(a.TeamKey, b.TeamKey) })
	return records
}

func recordGame[K comparable](sets map[K]map[string]struct{}, key K, id string) {
	if sets[key] == nil {
		sets[key] = make(map[string]struct{})
	}
	sets[key][id] = struct{}{}
}

type roleChampion struct {
	role Role
	id   int
}

type pickCount struct{ picks, wins int }
type draftSummary struct {
	roles    map[Role]int
	picks    map[roleChampion]pickCount
	banGames int
	bans     map[int]map[string]struct{}
}

func summarizeDraft(facts []draftFact) draftSummary {
	d := draftSummary{roles: make(map[Role]int), picks: make(map[roleChampion]pickCount), bans: make(map[int]map[string]struct{})}
	draftGames := make(map[string]struct{})
	for _, f := range facts {
		switch f.Action {
		case Ban:
			draftGames[f.GameID] = struct{}{}
			if f.ChampionID != nil {
				recordGame(d.bans, *f.ChampionID, f.GameID)
			}
		case Pick:
			if role := f.role(); role != "" && f.ChampionID != nil {
				d.roles[role]++
				key := roleChampion{role, *f.ChampionID}
				count := d.picks[key]
				count.picks++
				if f.Won {
					count.wins++
				}
				d.picks[key] = count
			}
		}
	}
	d.banGames = len(draftGames)
	return d
}

func (d draftSummary) rolePick(key roleChampion) RolePick {
	counts := d.picks[key]
	return RolePick{key.role, key.id, Frequency{counts.picks, d.roles[key.role]}, Frequency{counts.wins, counts.picks}}
}

func (d draftSummary) ban(id int) Frequency {
	return Frequency{len(d.bans[id]), d.banGames}
}

func (d draftSummary) report() DraftStats {
	out := DraftStats{RolePicks: make([]RolePick, 0, len(d.picks)), Bans: make([]ChampionBan, 0, len(d.bans))}
	for key := range d.picks {
		out.RolePicks = append(out.RolePicks, d.rolePick(key))
	}
	for id := range d.bans {
		out.Bans = append(out.Bans, ChampionBan{id, d.ban(id)})
	}
	slices.SortFunc(out.RolePicks, func(a, b RolePick) int {
		return cmp.Or(cmp.Compare(a.Role, b.Role), cmp.Compare(b.Picks.N, a.Picks.N), cmp.Compare(a.ChampionID, b.ChampionID))
	})
	slices.SortFunc(out.Bans, func(a, b ChampionBan) int {
		return cmp.Or(cmp.Compare(b.Bans.N, a.Bans.N), cmp.Compare(a.ChampionID, b.ChampionID))
	})
	return out
}
