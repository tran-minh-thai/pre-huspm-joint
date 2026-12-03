package experiments;

import java.io.Closeable;
import java.lang.management.GarbageCollectorMXBean;
import java.lang.management.ManagementFactory;
import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.List;
import java.util.Random;

/**
 * The two cells of the heap probe on DUNNHUMBY, each in one JVM, with the committed heap and the
 * garbage collections. The warm-up of HUSP-SP there once gave 7.6, 9.4, 5.5, 8.5 and 9.2 s for the
 * same mine in one JVM; the probe asks whether a heap committed from the start removes that spread.
 *
 * Both modes call the code of AutomatedExperimentRunner by reflection, so the code that is timed is
 * the code of the campaigns and nothing in the runner changes.
 *
 *   static  consecutive static mines of one arm on D_init at one threshold (runSingle, as SC1 calls
 *           it), with no forced collection between two mines, as in the warm-up the probe repeats.
 *           Needs -Dstatic.warmup=false, or the first call runs the adaptive warm-up.
 *     java -Xmx48g -Xss64m -Dstatic.warmup=false -Dalgo.only=HUSP-SP -Dresults.dir=DIR/ -cp build \
 *          experiments.HeapProbe static DUNNHUMBY HUSP-SP 5 [threshold]
 *     Every mine prints
 *     probe,<k>,<runtime_ms>,<candidates>,<committed_mb_before>,<used_mb_before>,<gc_count>,<gc_ms>
 *     with the collections that ran during the mine, summed over the collectors. Without a threshold
 *     it mines at the lowest threshold of the database.
 *
 *   stream  one long stream of one arm for one seed (runMixedArm, as the long scenarios call it), with
 *           the plan the runner builds for that seed. A campaign JVM runs the first three seeds in
 *           order; the stream of the first seed is the same as the first third of that JVM.
 *     java -Xmx48g -Xss64m -Dalgo.only=Pre-HUSPM-Joint -Dresults.dir=DIR/ -cp build \
 *          experiments.HeapProbe stream DUNNHUMBY Pre-HUSPM-Joint SC8 42
 *     The rows go to DIR/SC8_long.csv in the columns of the campaign; the run prints
 *     probe-stream,<seed>,<committed_mb_before>,<gc_count>,<gc_ms>,<wall_ms>
 */
public final class HeapProbe {

    private HeapProbe() {}

    public static void main(String[] args) throws Exception {
        if (args.length < 4) {
            System.err.println("usage: HeapProbe static <database> <arm> <mines> [threshold]");
            System.err.println("       HeapProbe stream <database> <arm> <scenario> <seed>");
            System.exit(2);
        }
        Class<?> runner = Class.forName("AutomatedExperimentRunner");
        String mode = args[0], database = args[1], arm = args[2];
        if (!((boolean) method(runner, "algoEnabled", String.class).invoke(null, arm))) {
            System.err.println("STOP: run with -Dalgo.only=" + arm + "; the runner skips every other arm");
            System.exit(2);
        }
        Object config = null;
        for (Object c : (List<?>) get(runner, null, "DATASETS")) {
            if (database.equals(get(c.getClass(), c, "name"))) config = c;
        }
        if (config == null) throw new IllegalArgumentException("no database " + database + " in the runner");
        String dir = (String) get(runner, null, "datasetDir");
        List<?> full = common.DatasetLoader.loadDataset(dir + database + "_seq.txt", dir + database + "_eui.txt");
        List<?> dInit = (List<?>) method(runner, "dInitFor", config.getClass(), List.class).invoke(null, config, full);
        double total = (double) method(runner, "sumUtility", List.class).invoke(null, dInit);
        Method context = method(runner, "setRunContext", long.class, int.class);
        switch (mode) {
            case "static": runStatic(runner, config, database, arm, dInit, total, context, args); break;
            case "stream": runStream(runner, config, database, arm, full, dInit, total, context, args); break;
            default: throw new IllegalArgumentException("mode is static or stream, not " + mode);
        }
    }

    private static void runStatic(Class<?> runner, Object config, String database, String arm, List<?> dInit,
                                  double total, Method context, String[] args) throws Exception {
        if (Boolean.parseBoolean(System.getProperty("static.warmup", "true"))) {
            System.err.println("STOP: run with -Dstatic.warmup=false, or the first call runs the adaptive warm-up");
            System.exit(2);
        }
        int mines = Integer.parseInt(args[3]);
        double[] sweep = (double[]) get(config.getClass(), config, "suSweep");
        double su = args.length > 4 ? Double.parseDouble(args[4]) : sweep[0];
        long seed = ((long[]) get(runner, null, "SEEDS"))[0];
        Method mine = method(runner, "runSingle", String.class, String.class, List.class, double.class,
                double.class, int.class, String.class);
        String tag = "SC1_su=" + su;
        System.out.printf("probe header: mode=static database=%s arm=%s mines=%d threshold=%s sequences=%d heap_max_mb=%d%n",
                database, arm, mines, su, dInit.size(), Runtime.getRuntime().maxMemory() >> 20);
        System.out.println("probe,mine,runtime_ms,candidates,committed_mb_before,used_mb_before,gc_count,gc_ms");
        for (int k = 0; k < mines; k++) {
            context.invoke(null, seed, 0);
            Runtime rt = Runtime.getRuntime();
            long committed = rt.totalMemory() >> 20, used = (rt.totalMemory() - rt.freeMemory()) >> 20;
            long[] before = gc();
            Object m = mine.invoke(null, arm, database, dInit, total, su, 0, tag);
            long[] after = gc();
            if (m == null) throw new IllegalStateException("the runner returned no row for mine " + (k + 1));
            long ms = (long) get(m.getClass(), m, "runtimeMs");
            long cand = (long) get(m.getClass(), m, "candidateCount");
            System.out.printf("probe,%d,%d,%d,%d,%d,%d,%d%n", k + 1, ms, cand, committed, used,
                    after[0] - before[0], after[1] - before[1]);
            System.out.flush();
            if (ms < 0) throw new IllegalStateException("mine " + (k + 1) + " failed (runtime " + ms + ")");
        }
    }

    private static void runStream(Class<?> runner, Object config, String database, String arm, List<?> full,
                                  List<?> dInit, double total, Method context, String[] args) throws Exception {
        String scenario = args[3];
        long seed = Long.parseLong(args[4]);
        List<?> rest = (List<?>) method(runner, "tailFrom", List.class, int.class).invoke(null, full, dInit.size());
        if (!common.StreamPlans.fits(scenario, castList(rest)))
            throw new IllegalStateException(database + " holds too few sequences after D_init for " + scenario);
        // the plan as runLongScenario builds it for this seed
        List<common.MixedPlan.Op> plan = common.StreamPlans.build(scenario, castList(dInit), castList(rest),
                new Random(seed + database.hashCode()));
        System.out.printf("probe header: mode=stream database=%s arm=%s scenario=%s seed=%d opSize=%d plan=%s heap_max_mb=%d%n",
                database, arm, scenario, seed, common.StreamPlans.opSize(castList(rest)),
                common.StreamPlans.summary(plan), Runtime.getRuntime().maxMemory() >> 20);
        String results = (String) get(runner, null, "RESULTS_DIR");
        Class<?> collectorClass = Class.forName("ResultCollector");
        Constructor<?> make = collectorClass.getDeclaredConstructor(String.class);
        Method arm1 = method(runner, "runMixedArm", config.getClass(), List.class, double.class, List.class,
                collectorClass, String.class);
        Runtime rt = Runtime.getRuntime();
        long committed = rt.totalMemory() >> 20;
        long[] before = gc();
        long t0 = System.nanoTime();
        try (Closeable col = (Closeable) make.newInstance(results + scenario + "_long.csv")) {
            context.invoke(null, seed, 0);
            method(runner, "beginVerify", String.class, String.class).invoke(null, scenario, database);
            arm1.invoke(null, config, dInit, total, plan, col, arm);
        }
        long wall = (System.nanoTime() - t0) / 1_000_000;
        long[] after = gc();
        System.out.println("probe-stream,seed,committed_mb_before,gc_count,gc_ms,wall_ms");
        System.out.printf("probe-stream,%d,%d,%d,%d,%d%n", seed, committed, after[0] - before[0],
                after[1] - before[1], wall);
    }

    @SuppressWarnings("unchecked")
    private static <T> List<T> castList(List<?> l) {
        return (List<T>) l;   // the same list object, as the runner passes it
    }

    /** Collections so far and their time in milliseconds, summed over the collectors. */
    private static long[] gc() {
        long n = 0, ms = 0;
        for (GarbageCollectorMXBean b : ManagementFactory.getGarbageCollectorMXBeans()) {
            if (b.getCollectionCount() > 0) n += b.getCollectionCount();
            if (b.getCollectionTime() > 0) ms += b.getCollectionTime();
        }
        return new long[]{n, ms};
    }

    private static Object get(Class<?> c, Object o, String name) throws Exception {
        Field f = c.getDeclaredField(name);
        f.setAccessible(true);
        return f.get(o);
    }

    private static Method method(Class<?> c, String name, Class<?>... types) throws Exception {
        Method m = c.getDeclaredMethod(name, types);
        m.setAccessible(true);
        return m;
    }
}
