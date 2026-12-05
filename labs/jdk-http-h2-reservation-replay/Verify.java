import com.sun.net.httpserver.*;
import java.io.IOException;
import java.net.*;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.sql.*;
import java.time.Duration;
import java.util.concurrent.atomic.AtomicReference;

class Verify {
    enum Fault { NONE, DROP_AFTER_COMMIT, ROLLBACK_BEFORE_COMMIT }
    record Reply(int code, String body, String tag) {}
    static HttpClient client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3)).build();
    static Connection db(String url) throws SQLException { return DriverManager.getConnection(url, "sa", ""); }
    static String tag(int version) { return "\"" + version + "\""; }
    static void ensure(boolean value, String label) {
        if (!value) throw new AssertionError(label);
    }
    static void init(String url) throws SQLException {
        try (var c=db(url); var q=c.createStatement()) {
            q.execute("CREATE TABLE tenant_guard(id INT PRIMARY KEY)");
            q.execute("INSERT INTO tenant_guard VALUES(1)");
            q.execute("CREATE TABLE stock(sku VARCHAR PRIMARY KEY, qty INT CHECK(qty>=0), ver INT NOT NULL)");
            q.execute("INSERT INTO stock VALUES('SKU-A',7,17),('SKU-B',4,3)");
            q.execute("CREATE TABLE receipt(req VARCHAR PRIMARY KEY, sku VARCHAR NOT NULL, units INT NOT NULL, remaining INT NOT NULL, ver INT NOT NULL)");
        }
    }
    static Reply state(Connection c, String sku) throws SQLException {
        try(var q=c.prepareStatement("SELECT qty, ver FROM stock WHERE sku=?")) {
            q.setString(1,sku);
            try(var r=q.executeQuery()) {
                if (!r.next()) return new Reply(404,"sku-not-found",null);
                return new Reply(200, Integer.toString(r.getInt(1)), tag(r.getInt(2)));
            }
        }
    }
    static Reply reserve(String url, String id, String sku, int units, String expected, Fault fault) throws SQLException {
        try(var c=db(url)) {
            c.setAutoCommit(false);
            try {
                // This small demo has one tenant. Its lock serializes receipt lookup and stock writes.
                try(var guard=c.createStatement(); var row=guard.executeQuery("SELECT id FROM tenant_guard WHERE id=1 FOR UPDATE")) {
                    ensure(row.next(), "missing tenant guard");
                }
                try(var q=c.prepareStatement("SELECT sku, units, remaining, ver FROM receipt WHERE req=?")) {
                    q.setString(1,id);
                    try(var r=q.executeQuery()) {
                        if (r.next()) {
                            var reply = sku.equals(r.getString(1)) && units==r.getInt(2)
                                ? new Reply(201,"reserved:"+r.getInt(3)+"/v"+r.getInt(4),null)
                                : new Reply(409,"request-id-payload-conflict",null);
                            c.rollback();
                            return reply;
                        }
                    }
                }
                Reply before=state(c,sku);
                if(before.code!=200 || expected==null || !before.tag.equals(expected) || Integer.parseInt(before.body)<units) {
                    c.rollback();
                    if(before.code!=200) return before;
                    if(expected==null) return new Reply(428,"if-match-required",null);
                    if(!before.tag.equals(expected)) return new Reply(412,"stale-stock",null);
                    return new Reply(409,"insufficient-stock",null);
                }
                int remaining=Integer.parseInt(before.body)-units;
                int version=Integer.parseInt(before.tag.substring(1,before.tag.length()-1))+1;
                try(var q=c.prepareStatement("UPDATE stock SET qty=?,ver=? WHERE sku=?")) {
                    q.setInt(1,remaining);q.setInt(2,version);q.setString(3,sku);
                    ensure(q.executeUpdate()==1,"stock update");
                }
                try(var q=c.prepareStatement("INSERT INTO receipt VALUES(?,?,?,?,?)")) {
                    q.setString(1,id);q.setString(2,sku);q.setInt(3,units);q.setInt(4,remaining);q.setInt(5,version);
                    ensure(q.executeUpdate()==1,"receipt insert");
                }
                if(fault==Fault.ROLLBACK_BEFORE_COMMIT) {
                    c.rollback();
                    return new Reply(503,"temporary-failure",null);
                }
                c.commit();
                return new Reply(201,"reserved:"+remaining+"/v"+version,null);
            } catch(Exception e) {
                c.rollback();
                throw e;
            }
        }
    }
    static void send(HttpExchange e, Reply r) throws IOException {
        byte[] bytes=r.body.getBytes(StandardCharsets.UTF_8);
        if(r.tag!=null) e.getResponseHeaders().set("ETag",r.tag);
        e.sendResponseHeaders(r.code,bytes.length);
        e.getResponseBody().write(bytes);
    }
    static HttpServer start(String url, Fault initial) throws IOException {
        var server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        var fault=new AtomicReference<>(initial);
        server.createContext("/",e -> {
            try(e) {
                String path=e.getRequestURI().getPath();
                if(!path.matches("/stock/SKU-[AB]")) { send(e,new Reply(404,"not-found",null)); return; }
                String sku=path.substring("/stock/".length());
                if(e.getRequestMethod().equals("GET")) {
                    try(var c=db(url)) { send(e,state(c,sku)); }
                } else if(e.getRequestMethod().equals("POST")) {
                    String id=e.getRequestHeaders().getFirst("Idempotency-Key");
                    String payload=new String(e.getRequestBody().readNBytes(4),StandardCharsets.UTF_8);
                    if(id==null || !id.matches("[A-Za-z0-9-]{1,24}") || !payload.matches("[1-9][0-9]{0,2}")) {
                        send(e,new Reply(400,"bad-request",null)); return;
                    }
                    Fault f=fault.getAndSet(Fault.NONE);
                    Reply r=reserve(url,id,sku,Integer.parseInt(payload),e.getRequestHeaders().getFirst("If-Match"),f);
                    if(f!=Fault.DROP_AFTER_COMMIT) send(e,r);
                    else ensure(r.code==201, "fault injection must follow a committed write");
                } else send(e,new Reply(404,"not-found",null));
            } catch(SQLException x) { throw new IOException(x); }
        });
        server.start();
        return server;
    }
    static Reply request(HttpServer server,String id,String sku,int qty,String etag) throws Exception {
        String route="/stock/"+(sku==null?"SKU-A":sku);
        var b=HttpRequest.newBuilder(URI.create("http://127.0.0.1:"+server.getAddress().getPort()+route)).timeout(Duration.ofSeconds(4));
        if(id!=null) {
            b.header("Idempotency-Key",id).POST(HttpRequest.BodyPublishers.ofString(Integer.toString(qty)));
            if(etag!=null) b.header("If-Match",etag);
        }
        var r=client.send(b.build(),HttpResponse.BodyHandlers.ofString());
        return new Reply(r.statusCode(),r.body(),r.headers().firstValue("ETag").orElse(null));
    }
    static void stock(HttpServer s,int qty,int version) throws Exception {
        ensure(request(s,null,null,0,null).equals(new Reply(200,""+qty,tag(version))),"unexpected stock");
    }
    static void receipts(String url,String expected) throws SQLException {
        try(var c=db(url);var q=c.createStatement();var r=q.executeQuery("SELECT req, remaining FROM receipt ORDER BY req")) {
            var got=new StringBuilder();
            while(r.next()) got.append(r.getString(1)).append('=').append(r.getInt(2)).append(';');
            ensure(got.toString().equals(expected),"unexpected receipts "+got);
        }
    }
    static void committed(String url) throws Exception {
        init(url);
        var s=start(url,Fault.DROP_AFTER_COMMIT);
        try {
            stock(s,7,17);
            try { request(s,"R-A","SKU-A",2,tag(17)); throw new AssertionError("expected lost response"); }
            catch(IOException expected) {}
            stock(s,5,18);
            receipts(url,"R-A=5;");
        } finally { s.stop(0); }
        // A new HTTP server opens separate JDBC connections to the same durable database.
        s=start(url,Fault.NONE);
        try {
            Reply first=new Reply(201,"reserved:5/v18",null);
            ensure(request(s,"R-A","SKU-A",2,tag(17)).equals(first),"lost response must replay with stale version");
            ensure(request(s,"R-A","SKU-A",2,tag(18)).equals(first),"refreshed version must not change identity");
            ensure(request(s,"R-A","SKU-A",1,tag(18)).code==409,"different units");
            ensure(request(s,"R-A","SKU-B",2,tag(3)).code==409,"different SKU");
            stock(s,5,18);
            receipts(url,"R-A=5;");
        } finally { s.stop(0); }
        System.out.println("committed/no reply: read=5/v18; replay=5/v18; one receipt");
    }
    static void rolledBack(String url) throws Exception {
        init(url);
        var s=start(url,Fault.ROLLBACK_BEFORE_COMMIT);
        try {
            ensure(request(s,"R-A","SKU-A",2,tag(17)).code==503,"rollback response");
            stock(s,7,17);
            receipts(url,"");
            ensure(request(s,"R-B","SKU-A",2,tag(17)).equals(new Reply(201,"reserved:5/v18",null)),"other request");
            stock(s,5,18);
            ensure(request(s,"R-A","SKU-A",2,tag(17)).code==412,"new identity must obey version");
            ensure(request(s,"R-A","SKU-A",2,null).code==428,"new identity requires version");
            Reply accepted=new Reply(201,"reserved:3/v19",null);
            ensure(request(s,"R-A","SKU-A",2,tag(18)).equals(accepted),"refresh and reserve");
            ensure(request(s,"R-A","SKU-A",2,tag(18)).equals(accepted),"duplicate receipt");
            stock(s,3,19);
            receipts(url,"R-A=3;R-B=5;");
        } finally { s.stop(0); }
        System.out.println("rolled back/other reserved: read=5/v18; fresh retry=3/v19; two receipts");
    }
    public static void main(String[] args) throws Exception {
        String root=Path.of(args[0]).toAbsolutePath().toString();
        committed("jdbc:h2:file:"+root+"/committed");
        rolledBack("jdbc:h2:file:"+root+"/rolled-back");
    }
}
