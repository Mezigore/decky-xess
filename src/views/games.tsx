import { Focusable } from "@decky/ui";
import { memo, useEffect, useMemo, useState } from "react";

import { GameCard, GameOverview, gameCard } from "../backend";
import { Button, Chip } from "../controls";

function known(game: GameOverview) {
  const { inject, xmx, fg, overlay } = game.plugin;
  return [inject && "XeSS replacement on", xmx && "Per-game XMX", fg && `FG ${fg}×`, overlay && "Overlay on",
    game.compat_record && "Saved Proton choice"].filter(Boolean).slice(0, 2).join(" · ");
}

const GameButton = memo(function GameButton({ game, card, active, running, disabled, select }: {
  game: GameOverview; card: GameCard | null | undefined; active: boolean; running: boolean; disabled: boolean; select: (id: number) => void;
}) {
  const badge = running ? "Running" : game.last_played ? "Last played" : null;
  const facts = card?.facts.slice(0, 2).join(" · ");
  const pending = known(game);
  return <Button className="xs-library-btn" label={game.name} active={active} disabled={disabled} action={() => select(game.appid)}>
    <span className="xs-library-line xs-line">
      <span>{game.name}{badge && <span className="xs-badge">{badge}</span>}</span>
      {card ? <Chip state={card.state} chip={card.chip} /> : pending && <span className="xs-muted">{card === null ? "Unavailable" : "Checking…"}</span>}
    </span>
    <span className="xs-library-line xs-muted">
      {card ? <>{card.path}{facts && ` · ${facts}`}</> : pending || (card === null ? "Unavailable · Open for details" : "Checking…")}
    </span>
  </Button>;
});

export function Games({ games, appId, runningId, disabled, select }: {
  games: GameOverview[]; appId: number | null; runningId: number | null; disabled: boolean; select: (id: number) => void;
}) {
  const ordered = useMemo(() => [...games].sort((a, b) => Number(b.appid === runningId) - Number(a.appid === runningId)),
    [games, runningId]);
  const [cards, setCards] = useState<Record<number, GameCard | null>>({});
  useEffect(() => {
    let closed = false;
    // Keep the list usable during slow scans. Leave the queue as soon as a card is chosen.
    async function fill() {
      for (const game of ordered) {
        if (game.card) continue;
        const card = await gameCard(game.appid).catch(() => null);
        if (closed) return;
        const result = card && !("error" in card) && card.appid === game.appid ? card : null;
        setCards((old) => ({ ...old, [game.appid]: result }));
      }
    }
    void fill();
    return () => { closed = true; };
  }, [ordered]);

  if (!ordered.length) return <div className="xs-muted">No installed games found.</div>;
  return <Focusable flow-children="column" className="xs-library">
    {ordered.map((first, index) => index % 2 === 0 && <Focusable flow-children="row" className="xs-columns" key={first.appid}>
      {ordered.slice(index, index + 2).map((game) => <GameButton key={game.appid} game={game}
        card={game.card ?? cards[game.appid]} running={game.appid === runningId} active={game.appid === appId}
        disabled={disabled} select={select} />)}
    </Focusable>)}
  </Focusable>;
}
