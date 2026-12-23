// Display names. Keep in step with strings.json (selector.category.options).
export const CATEGORY_LABELS: Record<string, string> = {
  dishwasher: "Dishwasher",
  refrigerator: "Refrigerator",
  freezer: "Freezer",
  oven: "Oven",
  range: "Range or cooktop",
  microwave: "Microwave",
  washer: "Washing machine",
  dryer: "Dryer",
  furnace: "Furnace",
  air_conditioner: "Air conditioner",
  heat_pump: "Heat pump",
  water_heater: "Water heater",
  water_softener: "Water softener",
  garbage_disposal: "Garbage disposal",
  range_hood: "Range hood",
  coffee_maker: "Coffee maker",
  vacuum: "Vacuum",
  lawn_mower: "Lawn mower",
  snow_blower: "Snow blower",
  generator: "Generator",
  pressure_washer: "Pressure washer",
  garage_door_opener: "Garage door opener",
  tool: "Tool",
  electronics: "Electronics",
  other: "Other",
};

/** The name shown for a category: the label of a built-in one, or the text someone typed. */
export const categoryLabel = (category: string): string => CATEGORY_LABELS[category] ?? category;

export const DOCUMENT_TYPES: Record<string, string> = {
  manual: "Manual",
  receipt: "Receipt",
  warranty: "Warranty",
  service_record: "Service record",
  other: "Document",
};
