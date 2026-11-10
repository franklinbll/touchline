
/**
 * Premier League club crests for the 2026–27 season.
 *
 * Keys are football-data.org team IDs.
 * Images are served from frontend/public/crests/.
 *
 * Prepared for future UI integration.
 */

export const teamCrests: Record<number, string> = {
  57: "/crests/57.png",     // Arsenal
  58: "/crests/58.png",     // Aston Villa
  61: "/crests/61.png",     // Chelsea
  62: "/crests/62.png",     // Everton
  63: "/crests/63.png",     // Fulham
  64: "/crests/64.png",     // Liverpool
  65: "/crests/65.png",     // Manchester City
  66: "/crests/66.png",     // Manchester United
  67: "/crests/67.png",     // Newcastle United
  71: "/crests/71.png",     // Sunderland
  73: "/crests/73.png",     // Tottenham Hotspur
  322: "/crests/322.png",   // Hull City
  341: "/crests/341.png",   // Leeds United
  349: "/crests/349.png",   // Ipswich Town
  351: "/crests/351.png",   // Nottingham Forest
  354: "/crests/354.png",   // Crystal Palace
  397: "/crests/397.png",   // Brighton & Hove Albion
  402: "/crests/402.png",   // Brentford
  1044: "/crests/1044.png", // AFC Bournemouth
  1076: "/crests/1076.png", // Coventry City
};

/**
 * Returns the crest URL for a given team ID.
 * Returns null when the team is not in the mapping.
 */
export function getTeamCrest(teamId: number): string | null {
  return teamCrests[teamId] ?? null;
}
