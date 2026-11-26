-- Execute with an explicitly selected database using insights-grant-readonly.
CREATE ROLE IF NOT EXISTS `insights`;
SET @insights_db_name := DATABASE();
SET @insights_grant_sql := CONCAT(
  'GRANT SELECT ON `', REPLACE(@insights_db_name, '`', '``'),
  '`.* TO `insights`'
);
PREPARE insights_stmt FROM @insights_grant_sql;
EXECUTE insights_stmt;
DEALLOCATE PREPARE insights_stmt;
