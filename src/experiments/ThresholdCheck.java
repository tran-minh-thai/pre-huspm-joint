package experiments;

import common.DatasetLoader;
import common.Sequence;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.List;

/**
 * Check the thresholds in use against the rule of ThresholdScan, with the probe of ThresholdScan itself.
 *
 * ThresholdScan searches for thresholds; this replays its checks on the thresholds the study uses
 * (common.Datasets), so that what the paper states about them can be read from a record rather than from
 * the search that once produced them. For every database:
 *   level   the mine of D_init at each of the four thresholds: its pattern count, against the target
 *           count of ThresholdScan.TARGETS and the acceptance band max(1, 10% of the target);
 *   cost    the gate of ThresholdScan.costGate: a probe at r_l times the lowest threshold, on D_init and
 *           on the whole database (a probe at threshold u mines down to r_l times u);
 *   trajectory  the gate of ThresholdScan.checkGates: the whole database at the highest threshold keeps
 *           at least TRAJECTORY_MIN_RATIO of the D_init count.
 * A probe is abandoned beyond the candidate budget or the time limit of ThresholdScan (its defaults
 * unless --max-candidates or --budget-sec are given). Pattern counts and the candidate budget do not
 * depend on the machine; the time limit does.
 *
 *   java -Xmx24g -Xss64m -cp build experiments.ThresholdCheck [DATABASE ...]
 */
public final class ThresholdCheck {

    private ThresholdCheck() {}

    public static void main(String[] args) throws Exception {
        List<String> only = new ArrayList<>();
        for (int i = 0; i < args.length; i++) {
            switch (args[i]) {
                case "--max-candidates": setStatic("maxCandidates", Long.parseLong(args[++i])); break;
                case "--budget-sec":     setStatic("budgetMs", Long.parseLong(args[++i]) * 1000L); break;
                default: only.add(args[i]);
            }
        }
        Method mine = ThresholdScan.class.getDeclaredMethod("mine", List.class, double.class, double.class);
        mine.setAccessible(true);
        Object[][] targets = (Object[][]) getStatic("TARGETS");
        double trajectory = (double) getStatic("TRAJECTORY_MIN_RATIO");
        System.out.printf("budgets: %,d candidates, %d s per probe; trajectory share %.2f%n",
                (long) getStatic("maxCandidates"), (long) getStatic("budgetMs") / 1000, trajectory);
        System.out.println("dataset,check,scope,uut,target,need,patterns,ms,status");
        List<common.Datasets.Entry> entries = new ArrayList<>(common.Datasets.all());
        entries.addAll(common.Datasets.replayed());
        for (common.Datasets.Entry e : entries) {
            if (!only.isEmpty() && !only.contains(e.name)) continue;
            int[] want = null;
            for (Object[] row : targets) if (row[0].equals(e.name)) want = (int[]) row[1];
            double rl = common.Datasets.slMinRatio(e.name);
            setStatic("currentRl", rl);
            List<Sequence> all = DatasetLoader.loadDataset(Paths.get("datasets", e.name + "_seq.txt").toString(),
                    Paths.get("datasets", e.name + "_eui.txt").toString());
            List<Sequence> dInit;
            Path last = Paths.get("datasets", e.name + "_final_seq.txt");
            if (Files.exists(last)) {                       // replayed from a log: the file is D_init
                dInit = all;
                all = DatasetLoader.loadDataset(last.toString(), Paths.get("datasets", e.name + "_eui.txt").toString());
            } else {
                dInit = new ArrayList<>(all.subList(0, common.Datasets.dInitCount(e.name, all.size())));
            }
            double tsuInit = 0, tsuAll = 0;
            for (Sequence s : dInit) tsuInit += s.sequenceUtility;
            for (Sequence s : all) tsuAll += s.sequenceUtility;
            int highest = -1;
            for (int k = 0; k < e.sweep.length; k++) {
                Object p = mine.invoke(null, dInit, tsuInit, e.sweep[k]);
                int n = (int) field(p, "patterns");
                boolean ab = (boolean) field(p, "abandoned");
                int t = want == null || k >= want.length ? -1 : want[k];
                boolean ok = !ab && t >= 0 && Math.abs(n - t) <= Math.max(1, t * 0.10);
                print(e.name, "level" + (k + 1) + (k == 1 ? "(default)" : ""), "D_init", e.sweep[k], t, -1,
                        ab ? -1 : n, (long) field(p, "ms"), ab ? "abandoned:" + field(p, "why") : ok ? "ok" : "off-target");
                if (k == e.sweep.length - 1) highest = ab ? -1 : n;
            }
            double lut = rl * e.sweep[0];
            for (String scope : new String[]{"D_init", "whole"}) {
                Object p = scope.equals("D_init") ? mine.invoke(null, dInit, tsuInit, lut) : mine.invoke(null, all, tsuAll, lut);
                boolean ab = (boolean) field(p, "abandoned");
                print(e.name, "cost", scope, lut, -1, -1, ab ? -1 : (int) field(p, "patterns"), (long) field(p, "ms"),
                        ab ? "fail:" + field(p, "why") : "pass");
            }
            Object p = mine.invoke(null, all, tsuAll, e.sweep[e.sweep.length - 1]);
            boolean ab = (boolean) field(p, "abandoned");
            int need = highest < 0 ? -1 : Math.max(1, (int) Math.ceil(trajectory * highest));
            int n = ab ? -1 : (int) field(p, "patterns");
            print(e.name, "trajectory", "whole", e.sweep[e.sweep.length - 1], -1, need, n, (long) field(p, "ms"),
                    ab ? "fail:" + field(p, "why") : need >= 0 && n >= need ? "pass" : "fail:collapsed");
            System.out.println("default is the second threshold: " + (e.sweep[1] == e.defaultUut ? "yes" : "NO")
                    + " (" + e.name + ")");
        }
    }

    private static void print(String d, String check, String scope, double uut, int target, int need, int n, long ms,
                              String status) {
        System.out.printf("%s,%s,%s,%.6f,%s,%s,%s,%d,%s%n", d, check, scope, uut, target < 0 ? "" : target,
                need < 0 ? "" : need, n < 0 ? "" : n, ms, status);
        System.out.flush();
    }

    private static Object field(Object o, String name) throws Exception {
        Field f = o.getClass().getDeclaredField(name);
        f.setAccessible(true);
        return f.get(o);
    }

    private static Object getStatic(String name) throws Exception {
        Field f = ThresholdScan.class.getDeclaredField(name);
        f.setAccessible(true);
        return f.get(null);
    }

    private static void setStatic(String name, Object v) throws Exception {
        Field f = ThresholdScan.class.getDeclaredField(name);
        f.setAccessible(true);
        f.set(null, v);
    }
}
