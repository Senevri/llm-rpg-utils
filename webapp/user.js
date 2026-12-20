// Disgusting.
return ((app) => {
    const fate = {
        ladder: [
            [8, "Legendary"],
            [7, "Epic"],
            [6, "Fantastic"],
            [5, "Superb"],
            [4, "Great"],
            [3, "Good"],
            [2, "Fair"],
            [1, "Average"],
            [0, "Mediocre"],
            [-1, "Poor"],
            [-Infinity, "Terrible"]
        ],

        roll(modifier = 0) {
            const dice = Array.from({ length: 4 }, () =>
                Math.floor(Math.random() * 3) - 1
            );

            const total = dice.reduce((sum, die) => sum + die, 0);
            const result = total + modifier;

            const descriptor = this.ladder.find(
                ([threshold]) => result >= threshold
            )[1];

            return {
                dice: dice.map(d => d === 1 ? "+" : d === -1 ? "-" : "0"),
                total,
                modifier,
                result,
                descriptor
            };
        }
    };
        // Register slash command using the `app.cmd` alias
    app.cmd("fate", ({ argsText, inline }) => {
            const mod = parseInt(argsText, 10) || 0;
            const r = fate.roll(mod);
            const sign = r.modifier >= 0 ? `+${r.modifier}` : `${r.modifier}`;

            if (inline) {
                return `[4dF ${sign}: ${r.result} ${r.descriptor}]`;
            }
            return `[Fate Roll ${sign}] Dice: (${r.dice.join(" ")}) = ${r.total} ${sign} -> **${r.result} (${r.descriptor})**`;
    }, { description: "Roll 4dF with optional modifier", inline: true });

    return {
        things() {
            console.log("hello. and stuff")
        },
        "stuff": "I hate everthing",
        fate
    }


})(app)
