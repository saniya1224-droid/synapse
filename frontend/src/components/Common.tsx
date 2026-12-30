import type { ReactNode } from "react";
import type { Place } from "../api";
import { headingPath, pageLabel } from "../lib/words";
import { type Piece, pieces } from "../lib/spans";

export type OpenPlace = (place: Place) => void;

export function Notice({ title, children, onClose }: { title: string; children: ReactNode; onClose?: () => void }) {
  return (
    <div className="notice" role="alert">
      <p>
        <strong>{title}</strong> {children}
      </p>
      {onClose && (
        <button type="button" className="plain" onClick={onClose}>
          Dismiss
        </button>
      )}
    </div>
  );
}

export function Marked({ text, marks, as: Tag }: { text: string; marks: [number, number][]; as: "b" | "ins" | "del" }) {
  return pieces(text, marks).map((piece: Piece, index) =>
    piece.marked ? <Tag key={index}>{piece.text}</Tag> : piece.text,
  );
}

/** "Employee Handbook, p. 1" with the headings above the passage. */
export function PlaceName({ place }: { place: Place }) {
  const path = headingPath(place);
  return (
    <span className="place">
      <cite>{place.title}</cite>, {pageLabel(place)}
      {path && <span className="path"> · {path}</span>}
    </span>
  );
}
