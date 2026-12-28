import { memo, useEffect, useMemo, useState } from "react";
import { Tile, TileOverview, gameTile } from "../backend";
import { readGame, useRefresh } from "../controller";
import { Button, Group, StatusMark } from "../controls";
import { formatTimes } from "../panel";

const GameButton = memo(function GameButton({ game, card, active, running, disabled, select, checking }: {
  game: TileOverview; card: Tile | null | undefined; active: boolean; running: boolean; disabled: boolean;
  select: (id: number) => void; checking: boolean;
}) {
  const badge = running ? "Running" : game.last_played ? "Last played" : null;
  const compact = checking ? "Checking the run…" : card ? formatTimes(card.compact, card.times)
    : card === null ? "Couldn't check game · Open for details" : "Checking…";
  return <Button className="xs-library-btn" active={active} disabled={disabled} action={() => select(game.appid)}>
    <span className="xs-library-line xs-line">
      <span>{game.name}{badge && <span className="xs-badge">{badge}</span>}</span>
      <StatusMark state={checking || card === undefined ? "pending" : card?.state ?? "neutral"} />
    </span>
    <span className="xs-library-line xs-muted">{compact}</span>
  </Button>;
});

export function Games({ games, appId, runningId, disabled, select, checking }: {
  games: TileOverview[]; appId: number | null; runningId: number | null; disabled: boolean;
  select: (id: number) => void; checking?: number[];
}) {
  const ordered = useMemo(() => [...games].sort((a, b) => Number(b.appid === runningId) - Number(a.appid === runningId)),
    [games, runningId]);
  const [cards, setCards] = useState<Record<number, Tile | null>>({});
  // Library tiles are from completed runs. Only the running game needs a live read.
  const live = useRefresh(String(runningId), async () => {
    if (runningId === null) return null;
    const { reply } = await readGame(runningId);
    return reply.found ? reply.card : null;
  });
  useEffect(() => {
    let closed = false;
    // Keep the list usable during slow scans. Leave the queue as soon as a card is chosen.
    async function fill() {
      for (const game of ordered) {
        if (game.card || game.appid === runningId) continue;
        const card = await gameTile(game.appid).catch(() => null);
        if (closed) return;
        const result = card && !("error" in card) && card.appid === game.appid ? card : null;
        setCards(old => ({ ...old, [game.appid]: result }));
      }
    }
    void fill();
    return () => { closed = true; };
  }, [ordered, runningId]);

  if (!ordered.length) return <div className="xs-muted">No installed games found.</div>;
  return <Group flow-children="grid" className="xs-library xs-columns">
    {ordered.map(game => <GameButton key={game.appid} game={game} checking={!!checking?.includes(game.appid)}
      card={game.appid === runningId ? live?.error ? null : live?.value : game.card ?? cards[game.appid]}
      running={game.appid === runningId} active={game.appid === appId}
      disabled={disabled} select={select} />)}
  </Group>;
}
