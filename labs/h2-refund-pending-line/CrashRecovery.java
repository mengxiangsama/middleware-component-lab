import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Proxy;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

/** Intercept only the test connection's commit boundary. All SQL goes to the H2 file. */
final class CrashRecovery extends Verify {
    private static final String KEY = "late";
    private static final Attempt PENDING = new Attempt(1,333,"PENDING");
    private static final Attempt SUCCESS = new Attempt(1,333,"SUCCESS");
    private static final Line EMPTY = new Line(3,1000,0,0,null);
    private static final Line HELD = new Line(3,1000,0,0,"A");
    private static final Line POSTED = new Line(3,1000,1,333,null);

    enum Point {
        DEFAULT_RESERVE_AFTER, DEFAULT_SETTLE_AFTER, RESERVE_BEFORE, RESERVE_AFTER, SETTLE_BEFORE, SETTLE_AFTER;

        boolean useDefault() { return this==DEFAULT_RESERVE_AFTER || this==DEFAULT_SETTLE_AFTER; }
        boolean freeze() { return this==DEFAULT_RESERVE_AFTER || this==RESERVE_BEFORE || this==RESERVE_AFTER; }
    }

    static String database(Path file,boolean useDefault) {
        return "jdbc:h2:file:"+file.toAbsolutePath()+";DB_CLOSE_ON_EXIT=FALSE;LOCK_TIMEOUT=8000"
            +(useDefault?"":";WRITE_DELAY=0");
    }

    private static void check(Connection c,Attempt a,Line expected) throws SQLException {
        equal(attempt(c,KEY,"A"),a);
        equal(line(c,KEY,false),expected);
        equal(attempt(c,KEY,"B"),null);
    }

    private static void pause(Enum<?> point) throws Exception {
        System.out.println("READY "+point);
        System.out.flush();
        // The controller never writes. A closed pipe means it disappeared.
        System.in.read();
        throw new IllegalStateException("controller disconnected");
    }

    @FunctionalInterface
    interface CommitCheck { void run() throws SQLException; }

    static Connection atCommit(Connection target, Enum<?> point, boolean before, CommitCheck inspect) {
        return (Connection) Proxy.newProxyInstance(CrashRecovery.class.getClassLoader(),
            new Class<?>[]{Connection.class}, (proxy,method,args)->{
                if(method.getName().equals("commit")) {
                    equal(target.getAutoCommit(),false);
                    inspect.run();
                    if(before) pause(point);
                    target.commit();
                    pause(point);
                    throw new AssertionError("unexpected return");
                }
                try { return method.invoke(target,args); }
                catch(InvocationTargetException ex) { throw ex.getCause(); }
            });
    }

    private static void worker(Path file,Point point) throws Exception {
        url=database(file,point.useDefault())+";IFEXISTS=TRUE";
        try(var c=connect()) {
            verifyDelay(c,point.useDefault());
            boolean freeze=point.freeze();
            check(c,freeze?null:PENDING,freeze?EMPTY:HELD);
            var intercepted=atCommit(c,point,point==Point.RESERVE_BEFORE || point==Point.SETTLE_BEFORE,
                    () -> check(c,freeze?PENDING:SUCCESS,freeze?HELD:POSTED));
            if(freeze) reserve(intercepted,KEY,"A",1);
            else settle(intercepted,KEY,"A",Result.SUCCESS);
            throw new AssertionError("operation returned to caller");
        }
    }

    private static void killAt(Path file,Point point) throws Exception {
        killAt(file, point, CrashRecovery.class);
    }

    static void killAt(Path file, Enum<?> point, Class<?> worker) throws Exception {
        var java=Path.of(System.getProperty("java.home"),"bin","java").toString();
        var child=new ProcessBuilder(java,"--class-path",System.getProperty("java.class.path"),
            worker.getName(),"--worker",file.toString(),point.name())
            .redirectError(ProcessBuilder.Redirect.INHERIT).start();
        activeChild=child;
        try(var signals=Executors.newVirtualThreadPerTaskExecutor()) {
            try {
                var ready=signals.submit(()->child.inputReader().readLine());
                equal(ready.get(20,TimeUnit.SECONDS),"READY "+point);
                child.destroyForcibly();
                equal(child.waitFor(10,TimeUnit.SECONDS),true);
                equal(child.exitValue(),137);
                System.out.println("KILLED "+point+" pid="+child.pid()+" exit="+child.exitValue());
            } finally {
                stopChild(child);
                activeChild=null;
            }
        }
    }

    static void prepare(Path schema,Path file,boolean useDefault) throws Exception {
        if(Files.exists(Path.of(file+".mv.db"))) throw new IllegalArgumentException("expected a fresh database");
        url=database(file,useDefault);
        try(var c=connect();var s=c.createStatement()) {
            for(String sql:Files.readString(schema).split(";")) if(!sql.isBlank()) s.execute(sql);
            verifyDelay(c,useDefault);
            System.out.println("H2 "+c.getMetaData().getDatabaseProductVersion()+" WRITE_DELAY="+(useDefault?500:0));
        }
        url+=";IFEXISTS=TRUE";
    }

    static void verifyDelay(Connection c,boolean useDefault) throws SQLException {
        try(var s=c.createStatement();var settings=s.executeQuery(
                "SELECT SETTING_VALUE FROM INFORMATION_SCHEMA.SETTINGS WHERE SETTING_NAME='WRITE_DELAY'")) {
            equal(settings.next(),true);
            equal(settings.getInt(1),useDefault?500:0);
        }
    }

    private static void checkHeld(Connection c) throws SQLException {
        check(c,PENDING,HELD);
        equal(reserve(c,KEY,"A",1),PENDING);
        try { reserve(c,KEY,"A",2); throw new AssertionError("changed units accepted"); }
        catch(IllegalArgumentException expected) { equal(expected.getMessage(),"same request ID, different units"); }
        equal(settle(c,KEY,"A",Result.UNKNOWN),false);
        try { reserve(c,KEY,"B",2); throw new AssertionError("B bypassed A"); }
        catch(IllegalStateException expected) { equal(expected.getMessage(),"another refund is unresolved"); }
        check(c,PENDING,HELD);
    }

    private static void audit(Connection c) throws SQLException {
        equal(line(c,KEY,false),new Line(3,1000,3,1000,null));
        equal(attempt(c,KEY,"A"),SUCCESS);
        equal(attempt(c,KEY,"B"),new Attempt(2,667,"SUCCESS"));
        try(var s=c.createStatement();var r=s.executeQuery(
                "SELECT COUNT(*),SUM(units),SUM(cents) FROM refund_attempt WHERE line_id='late'")) {
            equal(r.next(),true);
            equal(r.getInt(1),2);
            equal(r.getInt(2),3);
            equal(r.getInt(3),1000);
        }
    }

    public static void main(String[] args) throws Exception {
        if(args.length==3 && args[0].equals("--worker")) {
            worker(Path.of(args[1]),Point.valueOf(args[2]));
            return;
        }
        if(args.length!=2) throw new IllegalArgumentException("expected schema and fresh directory");
        Runtime.getRuntime().addShutdownHook(new Thread(()->stopChild(activeChild)));
        var schema=Path.of(args[0]);
        var dir=Path.of(args[1]);
        var control=dir.resolve("delayed-reserve");
        prepare(schema,control,true);
        killAt(control,Point.DEFAULT_RESERVE_AFTER);
        try(var c=connect()) {
            // Flush timing varies. A missing pair and a durable pair must be distinguished.
            boolean absent=attempt(c,KEY,"A")==null;
            check(c,absent?null:PENDING,absent?EMPTY:HELD);
            System.out.println("OBSERVED default after reserve commit: "+(absent?"A absent, slot empty":"A PENDING/333, slot A"));
        }

        // Start a separate case with a cleanly closed, durable A. Only settlement can be lost here.
        var settlement=dir.resolve("delayed-settle");
        prepare(schema,settlement,true);
        try(var c=connect()) { equal(reserve(c,KEY,"A",1),PENDING); }
        killAt(settlement,Point.DEFAULT_SETTLE_AFTER);
        try(var c=connect()) {
            boolean pending=PENDING.equals(attempt(c,KEY,"A"));
            check(c,pending?PENDING:SUCCESS,pending?HELD:POSTED);
            System.out.println("OBSERVED default after settle commit: "+(pending?"A PENDING/333, confirmed=0/0":"A SUCCESS/333, confirmed=1/333"));
            equal(settle(c,KEY,"A",Result.SUCCESS),pending);
            equal(settle(c,KEY,"A",Result.SUCCESS),false);
        }
        try(var c=connect()) { check(c,SUCCESS,POSTED); }
        System.out.println("PASS default settle recovery: replay verified outcome only, confirmed=1/333");

        var file=dir.resolve("immediate");
        prepare(schema,file,false);
        killAt(file,Point.RESERVE_BEFORE);
        try(var c=connect()) {
            check(c,null,EMPTY);
            System.out.println("PASS before reserve commit: A absent, slot empty, confirmed=0/0");
        }
        // No send took place. Retry the exact same reservation in the next worker.
        killAt(file,Point.RESERVE_AFTER);
        try(var c=connect()) {
            checkHeld(c);
            System.out.println("PASS after reserve commit: A PENDING/333, changed units refused, UNKNOWN blocks B");
        }
        killAt(file,Point.SETTLE_BEFORE);
        try(var c=connect()) {
            checkHeld(c);
            System.out.println("PASS before settle commit: A PENDING/333, confirmed=0/0, B absent");
        }
        // Replay only the already verified synthetic outcome. No second channel request.
        killAt(file,Point.SETTLE_AFTER);
        try(var c=connect()) {
            check(c,SUCCESS,POSTED);
            equal(settle(c,KEY,"A",Result.SUCCESS),false);
            try { settle(c,KEY,"A",Result.FAILED); throw new AssertionError("conflicting terminal accepted"); }
            catch(IllegalStateException expected) { equal(expected.getMessage(),"conflicting terminal outcome"); }
            check(c,SUCCESS,POSTED);
            System.out.println("PASS after settle commit: A SUCCESS/333, replay unchanged, conflict rejected");
            equal(reserve(c,KEY,"B",2),new Attempt(2,667,"PENDING"));
            equal(settle(c,KEY,"B",Result.SUCCESS),true);
            equal(settle(c,KEY,"B",Result.SUCCESS),false);
        }
        try(var c=connect()) { audit(c); }
        System.out.println("PASS reopened audit: A=333, B=667, attempts=2, confirmed=3/1000, slot empty");
    }
}
