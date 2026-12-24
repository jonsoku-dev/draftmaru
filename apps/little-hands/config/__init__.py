"""Register PyMySQL as the MySQL driver before Django loads the settings."""
import pymysql

pymysql.install_as_MySQLdb()
