// server.js
// Simple Node backend to serve static files and (optionally) fetch Riot match data.

const express = require("express");
const path = require("path");

const app = express();

// === CONFIG ===
// You can override this via the RIOT_API_KEY env var if you want.
const RIOT_API_KEY = process.env.RIOT_API_KEY || "RGAPI-8f31750f-bab3-4890-a085-e1a105308a8c";
const ROUTING_REGION = process.env.ROUTING_REGION || "americas"; // americas | europe | asia
const PORT = process.env.PORT || 3000;

// In-memory cache: matchId -> full match payload
const matchCache = new Map();

// Fetch match from Riot (with simple cache)
async function fetchMatchFromRiot(matchId) {
  if (!RIOT_API_KEY) {
    throw new Error("RIOT_API_KEY not configured");
  }

  if (matchCache.has(matchId)) {
    return matchCache.get(matchId);
  }

  const url = `https://${ROUTING_REGION}.api.riotgames.com/lol/match/v5/matches/${encodeURIComponent(
    matchId
  )}?api_key=${encodeURIComponent(RIOT_API_KEY)}`;

  const res = await fetch(url);
  if (!res.ok) {
    throw new Error(`Riot API error for ${matchId}: ${res.status} ${res.statusText}`);
  }

  const data = await res.json();
  matchCache.set(matchId, data);
  return data;
}

// Serve static files from current directory
app.use(express.static(path.join(__dirname)));

// API endpoint: /api/match/:matchId?puuid=...
app.get("/api/match/:matchId", async (req, res) => {
  if (!RIOT_API_KEY) {
    return res
      .status(503)
      .json({ error: "Riot API disabled – set RIOT_API_KEY to enable /api/match" });
  }

  const { matchId } = req.params;
  const { puuid } = req.query;

  if (!matchId) {
    return res.status(400).json({ error: "matchId is required" });
  }

  try {
    const match = await fetchMatchFromRiot(matchId);
    const info = match.info || {};
    const participants = info.participants || [];

    let participant = null;
    if (puuid) {
      participant = participants.find((p) => p.puuid === puuid);
    }

    if (!participant) {
      return res.status(404).json({ error: "Participant not found for this match/puuid" });
    }

    const responsePayload = {
      matchId,
      gameDuration: info.gameDuration,
      gameCreation: info.gameCreation,
      queueId: info.queueId,
      participant: {
        puuid: participant.puuid,
        summonerName: participant.summonerName,
        championName: participant.championName,
        placement: participant.placement,
        kills: participant.kills,
        deaths: participant.deaths,
        assists: participant.assists,
        goldEarned: participant.goldEarned,
        totalDamageDealtToChampions: participant.totalDamageDealtToChampions,
        totalDamageTaken: participant.totalDamageTaken,
        items: [
          participant.item0,
          participant.item1,
          participant.item2,
          participant.item3,
          participant.item4,
          participant.item5,
          participant.item6,
        ],
      },
    };

    res.json(responsePayload);
  } catch (err) {
    console.error("Error fetching match:", err);
    res.status(500).json({ error: "Failed to fetch match from Riot API" });
  }
});

app.listen(PORT, () => {
  console.log(`✅ Server listening on http://localhost:${PORT}`);
});
