import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

const SHARED_PY_SCHEMAS = join(
  import.meta.dirname ?? ".",
  "../../packages/python/mckesson-onboard-shared-api/src/shared_api/schemas.py",
);
const SHARED_TS_SCHEMAS_DIR = join(
  import.meta.dirname ?? ".",
  "../../packages/js/api-types/src/schemas",
);

function extractPydanticModels(pySource: string): string[] {
  const models: string[] = [];
  // Only check BaseModel subclasses (data shapes). Enums are inlined in Zod schemas.
  const regex = /^class\s+(\w+)\(BaseModel\)/gm;
  let match: RegExpExecArray | null;
  while ((match = regex.exec(pySource)) !== null) {
    models.push(match[1]);
  }
  return models;
}

function extractZodExports(tsDir: string): string[] {
  const exports: string[] = [];
  const files = readdirSync(tsDir).filter((f) => f.endsWith(".ts"));
  for (const file of files) {
    const source = readFileSync(join(tsDir, file), "utf-8");
    const regex = /export\s+(?:const|type)\s+(\w+)/g;
    let match: RegExpExecArray | null;
    while ((match = regex.exec(source)) !== null) {
      exports.push(match[1]);
    }
  }
  return exports;
}

function main(): void {
  const pySource = readFileSync(SHARED_PY_SCHEMAS, "utf-8");
  const pyModels = extractPydanticModels(pySource);
  const tsExports = extractZodExports(SHARED_TS_SCHEMAS_DIR);

  const missing: string[] = [];
  for (const model of pyModels) {
    const hasSchema = tsExports.some(
      (e) => e === model || e === `${model}Schema`,
    );
    if (!hasSchema) {
      missing.push(model);
    }
  }

  if (missing.length > 0) {
    console.error("Contract drift detected! Missing TS schemas for:");
    for (const m of missing) {
      console.error(`  - ${m}`);
    }
    process.exit(1);
  }

  console.log(
    `All ${pyModels.length} Pydantic models have matching Zod schemas.`,
  );
}

main();
