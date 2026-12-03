package io.github.middlewarelab.mybatisbatch;

import com.baomidou.mybatisplus.core.batch.MybatisBatch;
import java.util.List;
import org.apache.ibatis.executor.BatchResult;
import org.apache.ibatis.session.SqlSessionFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

@Service
public class StockBatchImporter {
    private static final int FLUSH_SIZE = 2;
    private final SqlSessionFactory sessions;
    private final TransactionTemplate transactions;

    public StockBatchImporter(SqlSessionFactory sessions, PlatformTransactionManager transactionManager) {
        this.sessions = sessions;
        this.transactions = new TransactionTemplate(transactionManager);
    }

    public List<BatchResult> importRows(List<StockRow> rows) {
        var insert = new MybatisBatch.Method<StockRow>(StockMapper.class).insert();
        // MybatisBatch flushes every chunk on the Spring-bound connection; this transaction owns the commit.
        return transactions.execute(status -> new MybatisBatch<>(sessions, rows, FLUSH_SIZE).execute(false, insert));
    }
}
