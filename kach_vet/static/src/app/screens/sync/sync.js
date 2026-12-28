/** @odoo-module **/
// Changes made without a connection: what is waiting, and what needs a decision.
import { Component, useState } from "@odoo/owl";
import { KachVetIcon } from "../../../shared/kach_vet_icons";
import { Button, EmptyState } from "../../components/components";
import { outbox, resolve } from "../../core/outbox";
import { registerRoute } from "../../core/router";

const NAMES = {
    mortality: "Deaths", culls: "Culls", sold: "Sold", added: "Added", feed_kg: "Feed (kg)", water_litres: "Water (litres)",
    eggs_collected: "Eggs collected", eggs_cracked: "Cracked eggs", avg_weight_g: "Average weight (g)", weighed_count: "Birds weighed",
    mortality_cause: "Cause of death", notes: "Notes", name: "Name", sex: "Sex", tag_no: "Tag", breed_id: "Breed",
};

class SyncList extends Component {
    static template = "kach_vet.SyncList";
    static components = { Button, EmptyState, KachVetIcon };
    static props = ["*"];
    setup() {
        this.outbox = useState(outbox);
        outbox.refresh();
    }
    rows(item) {
        const show = (v) => (v === null || v === undefined || v === "" ? "–" : String(v));
        return item.fields.map((key) => ({ key, label: NAMES[key] || key, mine: show(item.body[key]), theirs: show(item.server[key]) }));
    }
    /** Two daily records for one day: the higher number of deaths is the safer one to keep (plan). */
    suggestTheirs(item) {
        return Number(item.server?.mortality || 0) > Number(item.body.mortality || 0);
    }
    act(item, choice) {
        resolve(item, choice);
    }
}

registerRoute("/sync", { component: SyncList, title: "Waiting to sync", back: "/" });
