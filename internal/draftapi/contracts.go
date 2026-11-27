package draftapi

import (
	"riftconsole/internal/appstore"
	"riftconsole/internal/draft"
	"riftconsole/internal/reporting"
)

type Problem struct {
	Code    string `json:"code"`
	Message string `json:"message"`
}

type SeriesSummary struct {
	SeriesID appstore.SeriesID `json:"seriesId"`
	Format   draft.Format      `json:"format"`
	Teams    [2]draft.TeamKey  `json:"teams"`
	Revision draft.Revision    `json:"revision"`
}

type SeriesList struct {
	Series []SeriesSummary `json:"series"`
}

type CreateSeriesRequest struct {
	Format draft.Format    `json:"format"`
	Teams  []draft.TeamKey `json:"teams"`
}

type Action struct {
	Side       draft.Side       `json:"side"`
	Kind       draft.Kind       `json:"kind"`
	ChampionID draft.ChampionID `json:"championId"`
}

type ActionInput struct {
	Side       draft.Side        `json:"side"`
	Kind       draft.Kind        `json:"kind"`
	ChampionID *draft.ChampionID `json:"championId"`
}

type CommandRequest struct {
	Revision *draft.Revision      `json:"revision"`
	Kind     appstore.CommandKind `json:"kind"`
	TeamKey  *draft.TeamKey       `json:"teamKey,omitempty"`
	Action   *ActionInput         `json:"action,omitempty"`
}

type Turn struct {
	Step    int           `json:"step"`
	Side    draft.Side    `json:"side"`
	Kind    draft.Kind    `json:"kind"`
	Phase   draft.Phase   `json:"phase"`
	TeamKey draft.TeamKey `json:"teamKey"`
}

type Game struct {
	Number        int           `json:"number"`
	BlueTeamKey   draft.TeamKey `json:"blueTeamKey"`
	RedTeamKey    draft.TeamKey `json:"redTeamKey"`
	Actions       []Action      `json:"actions"`
	WinnerTeamKey draft.TeamKey `json:"winnerTeamKey,omitempty"`
}

type IneligibleChampion struct {
	ChampionID draft.ChampionID `json:"championId"`
	Reason     string           `json:"reason"`
}

type Board struct {
	SeriesID         appstore.SeriesID    `json:"seriesId"`
	Format           draft.Format         `json:"format"`
	Teams            [2]draft.TeamKey     `json:"teams"`
	Score            [2]int               `json:"score"`
	WinnerTeamKey    draft.TeamKey        `json:"winnerTeamKey,omitempty"`
	Revision         draft.Revision       `json:"revision"`
	Games            []Game               `json:"games"`
	NextTurn         *Turn                `json:"nextTurn"`
	LegalChampionIDs []int                `json:"legalChampionIds"`
	Ineligible       []IneligibleChampion `json:"ineligible"`
	CanSkipBan       bool                 `json:"canSkipBan"`
	CanUndo          bool                 `json:"canUndo"`
	CanStartGame     bool                 `json:"canStartGame"`
	CanFinishGame    bool                 `json:"canFinishGame"`
}

type SimulationRequest struct {
	Revision *draft.Revision `json:"revision"`
	Actions  []ActionInput   `json:"actions"`
}

type SimulationResult struct {
	BaseRevision draft.Revision `json:"baseRevision"`
	Board        Board          `json:"board"`
}

type RecommendationsResult struct {
	Revision         draft.Revision             `json:"revision"`
	Action           draft.Kind                 `json:"action"`
	TeamKey          draft.TeamKey              `json:"teamKey"`
	OpponentKey      draft.TeamKey              `json:"opponentKey"`
	Side             string                     `json:"side"`
	Role             string                     `json:"role"`
	Cohort           reporting.Cohort           `json:"cohort"`
	Recommendations  []reporting.Recommendation `json:"recommendations"`
	RoleFit          *reporting.RoleFit         `json:"roleFit,omitempty"`
	PhaseSuggestions PhaseSuggestions           `json:"phaseSuggestions"`
	Matchups         []reporting.LaneMatchup    `json:"matchups"`
}

type PhaseSuggestions struct {
	Phase         draft.Phase                `json:"phase"`
	Side          draft.Side                 `json:"side"`
	Picks         []reporting.SuggestedPick  `json:"picks"`
	Bans          []reporting.Recommendation `json:"bans"`
	RemainingBans int                        `json:"remainingBans,omitempty"`
}

type MatchupsResult struct {
	Revision draft.Revision          `json:"revision"`
	Cohort   reporting.Cohort        `json:"cohort"`
	Matchups []reporting.LaneMatchup `json:"matchups"`
}

type CreatePlanRequest struct {
	Choices []ActionInput    `json:"choices,omitempty"`
	Game    *InitialGamePlan `json:"game,omitempty"`
}

type InitialGamePlan struct {
	GameNumber int `json:"gameNumber"`
	appstore.GamePlan
}

type AppendPlanRevisionRequest struct {
	ExpectedRevision *int64 `json:"expectedRevision"`
	appstore.GamePlan
}

type PlanRevisionList struct {
	PlanID     appstore.PlanID             `json:"planId"`
	GameNumber int                         `json:"gameNumber"`
	Revisions  []appstore.GamePlanRevision `json:"revisions"`
}

type CoachPlan struct {
	PlanID   appstore.PlanID   `json:"planId"`
	SeriesID appstore.SeriesID `json:"seriesId"`
	Choices  []Action          `json:"choices"`
}

type PlanList struct {
	Plans                  []CoachPlan `json:"plans"`
	GameRevisionsAvailable bool        `json:"gameRevisionsAvailable"`
}

type PutTierRequest struct {
	ChampionID draft.ChampionID `json:"championId"`
	Tier       appstore.Tier    `json:"tier"`
}

type ChampionTier struct {
	TeamKey    draft.TeamKey    `json:"teamKey"`
	Role       appstore.Role    `json:"role"`
	ChampionID draft.ChampionID `json:"championId"`
	Tier       appstore.Tier    `json:"tier"`
}

type TierList struct {
	Tiers []ChampionTier `json:"tiers"`
}
