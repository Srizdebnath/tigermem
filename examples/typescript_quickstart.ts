/**
 * Offline TypeScript quickstart for TigerMem using SQLiteStore (node:sqlite).
 */

import { TigerMem } from "../typescript/src/client.ts";
import { SQLiteStore } from "../typescript/src/stores/sqlite.ts";

async function main(): Promise<void> {
	const store = new SQLiteStore(":memory:");
	const mem = new TigerMem(store, { ns: "quickstart", preset: "light" });

	await mem.initialize();
	try {
		const { entity: alice } = await mem.entities.create("Person", "Alice", {
			aliases: ["Alice Chen"],
			properties: { role: "Principal Engineer" },
		});
		const { entity: acme } = await mem.entities.create("Organization", "Acme", {
			properties: { domain: "graph-ai" },
		});
		const { relation: rel } = await mem.relations.create(alice.id, "WORKS_AT", acme.id, {
			properties: { team: "Platform" },
			event_time: "2025-01-15T00:00:00Z",
		});

		const found = await mem.entities.find("Alice");
		const relations = await mem.relations.list({ fromId: alice.id });

		console.log(
			JSON.stringify(
				{
					createdEntityIds: [alice.id, acme.id],
					createdRelationId: rel.id,
					foundEntities: found.length,
					activeRelations: relations.items.length,
				},
				null,
				2,
			),
		);
	} finally {
		await mem.close();
	}
}

main().catch((err) => {
	console.error(err);
	process.exit(1);
});
