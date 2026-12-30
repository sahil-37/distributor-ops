"use client";

import { useEffect, useState } from "react";

import FindList from "./FindList";
import FindOne from "./FindOne";

/** One product or a whole list. A list's address keeps ?list=, so a reload
 * comes back to it while it runs. */
export default function FindImage() {
  const [tab, setTab] = useState<"one" | "list">("one");
  const [listId, setListId] = useState("");

  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("list");
    if (!id) return;
    setListId(id);
    setTab("list");
  }, []);

  function openList(id: string) {
    setListId(id);
    window.history.replaceState(null, "", id ? `?list=${id}` : window.location.pathname);
  }

  return (
    <>
      <div className="ex-tabs" role="tablist" aria-label="How many products">
        {(["one", "list"] as const).map((t) => (
          <button
            key={t}
            type="button"
            role="tab"
            className="ex-tab"
            aria-selected={tab === t}
            onClick={() => setTab(t)}
          >
            {t === "one" ? "One product" : "A list"}
          </button>
        ))}
      </div>
      {/* Both stay mounted, so switching tabs does not lose a search. */}
      <div hidden={tab !== "one"}>
        <FindOne />
      </div>
      <div hidden={tab !== "list"}>
        <FindList listId={listId} onList={openList} />
      </div>
    </>
  );
}
