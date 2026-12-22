import { useEffect, useRef } from "react";
import { Callout } from "../page";

/** The message of a refusal about one rule, Kind or Area, under it, scrolled into view once it shows. */
export function RowRefusal({ message }: { message: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    ref.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [message]);
  return (
    <div ref={ref}>
      <Callout tone="danger" role="alert">
        {message}
      </Callout>
    </div>
  );
}
