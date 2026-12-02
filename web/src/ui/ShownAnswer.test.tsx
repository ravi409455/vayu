import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import type { FormVersion } from "../api/types";
import type { Answers } from "../lib/formSpec";
import { FormRenderer } from "./FormRenderer";

const field = (key: string, label: string, type: string, config: Record<string, unknown> = {}) => ({
  id: key.length + label.length,
  section: 1,
  key,
  label,
  helper_text: "",
  type,
  config,
  required: false,
  required_if: null,
  show_if: null,
  visible: true,
  order: 0,
  is_system: false,
  access: {},
  locked: false,
  library: null,
  level: "edit",
});
const TREE = {
  id: 7,
  checks: [],
  pages: [
    {
      id: 1,
      title: "Car",
      sections: [
        {
          id: 1,
          title: "Car",
          fields: [
            field("km", "Odometer", "number"),
            field("km_again", "Odometer you typed", "show_answer", { source: "inspection.km" }),
            field("city_seen", "City", "show_answer", { source: "booking.city" }),
            field("tyres_seen", "Tyres", "show_answer", { source: "end.tyres" }),
          ],
        },
      ],
    },
  ],
} as unknown as FormVersion;

function Form() {
  const [values, setValues] = useState<Answers>({});
  return (
    <FormRenderer
      kind="inspection"
      tree={TREE}
      values={values}
      ctx={{ booking: { city: "Delhi" } }}
      onChange={(k, v) => setValues((x) => ({ ...x, [k]: v }))}
    />
  );
}

describe("Show answer in any form", () => {
  it("reads this form's own answer live, a booking answer, and says when there is none yet", async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <Form />
      </QueryClientProvider>,
    );
    expect(screen.getAllByText("Not answered yet")).toHaveLength(1); // the odometer, not typed yet
    expect(screen.getByText("Delhi")).toBeInTheDocument(); // the booking's, its form not loaded here
    expect(screen.getByText("This question isn't in this booking's forms.")).toBeInTheDocument();
    await userEvent.type(screen.getByRole("spinbutton", { name: "Odometer" }), "12400");
    expect(screen.queryByText("Not answered yet")).toBeNull();
    expect(screen.getByText(/12,?400/)).toBeInTheDocument();
  });
});
